"""Runs the real load, dbt build, model and API on made-up data."""

import json
import math
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
from conftest import report_bytes
from fastapi.testclient import TestClient

from demand_platform import model, monitoring, warehouse, weather
from demand_platform.api import app
from demand_platform.config import CITIES, IST
from demand_platform.storage import RawStore

FIRST = date(2025, 1, 1)
DAYS = 100
CORRECTED = FIRST + timedelta(days=60)
SPIKE = datetime(2025, 1, 20, 15)


def demand(time) -> float:
    if datetime(time.year, time.month, time.day, time.hour) == SPIKE:
        return 90_000
    weekend = 0.93 if time.weekday() >= 5 else 1
    trend = 1 + 0.0005 * (time.date() - FIRST).days
    return round(200_000 * weekend * trend * (1 + 0.1 * math.sin(time.hour / 24 * 2 * math.pi)) + time.minute, 2)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from demand_platform.config import Paths

    paths = Paths(tmp_path_factory.mktemp("data"))
    store = RawStore(paths.raw)
    for n in range(DAYS):
        day = FIRST + timedelta(days=n)
        noon_next_day = datetime.combine(day + timedelta(days=1), datetime.min.time(), IST) + timedelta(hours=12)
        store.save("psp", day, report_bytes(day, demand), ".xlsx", noon_next_day)
    # Five days later, one day is corrected upwards by 10,000 MW.
    late = datetime.combine(CORRECTED + timedelta(days=5), datetime.min.time(), IST)
    store.save("psp", CORRECTED, report_bytes(CORRECTED, lambda t: demand(t) + 10_000), ".xlsx", late)
    hours = [f"2025-01-15T{hour:02d}:00" for hour in range(24)]
    document = {"time": hours} | {name: list(range(24)) for name in weather.VARIABLES}
    store.save(weather.dataset(CITIES[0]), date(2025, 1, 15), json.dumps(document).encode(), ".json")

    warehouse.load(paths)
    warehouse.run_dbt(paths)
    return paths


def value(paths, sql):
    return warehouse.query(paths, sql).iloc[0, 0]


def test_both_versions_are_kept_and_the_latest_is_current(built):
    noon = f"{CORRECTED} 12:00"
    versions = warehouse.query(
        built, f"select * from demand_versions where hour_ist = '{noon}' order by known_from"
    )
    assert len(versions) == 2
    assert versions["known_to"].iloc[0] == versions["known_from"].iloc[1]
    current = value(built, f"select demand_mw from demand_hourly where hour_ist = '{noon}'")
    assert current == versions["demand_mw"].iloc[1]


def test_a_later_correction_does_not_leak_into_an_earlier_forecast(built):
    def lag(column, days):
        return value(built, f"select {column} from features where hour_ist = '{CORRECTED + timedelta(days)} 12:00'")

    # Two days later the correction was unknown. Seven days later it was known.
    assert lag("demand_7d_ago", 7) - lag("demand_2d_ago", 2) == pytest.approx(10_000)


def test_the_newest_demand_used_is_two_days_old(built):
    last = FIRST + timedelta(days=DAYS - 1)
    known = "select count(demand_2d_ago) from features where cutoff_ist = "
    assert value(built, f"{known} '{last + timedelta(days=2)}'") == 24
    assert value(built, f"{known} '{last + timedelta(days=3)}'") == 0


def test_spike_is_flagged_and_left_out_of_calculations(built):
    row = warehouse.query(built, f"select * from demand_hourly where hour_ist = '{SPIKE}'").iloc[0]
    assert row["quality_issue"] == "spike"
    assert row["demand_mw"] < 91_000
    assert pd.isna(row["clean_demand_mw"])


def test_weather_is_matched_to_the_middle_of_the_demand_hour(built):
    # 07:00 UTC is 12:30 IST, the middle of the hour that starts at 12:00 IST.
    assert value(built, "select temperature_delhi from weather_hourly where hour_ist = '2025-01-15 12:00'") == 7


def test_training_data_ends_before_the_forecast_is_made(built):
    frame = model.load_features(built)
    moment = pd.Timestamp("2025-03-01")
    assert model.known_before(frame, moment)["hour_ist"].max() == pd.Timestamp("2025-02-27 23:00")


def test_train_forecast_score_and_serve(built, monkeypatch):
    monkeypatch.setenv("DEMAND_DATA_DIR", str(built.root))
    client = TestClient(app)
    assert client.get("/health").json()["status"] == "not ready"

    frame = model.load_features(built)
    details = model.train(built, frame)
    assert details["promoted"] == (
        details["holdout"]["model"]["mae_mw"]
        < min(details["holdout"][name]["mae_mw"] for name in model.BASELINES)
    )
    last = FIRST + timedelta(days=DAYS - 1)
    issued = datetime.combine(last, datetime.min.time(), timezone.utc)
    model.forecast_day(built, frame, last + timedelta(days=2), issued)
    model.forecast_day(built, frame, last, issued - timedelta(days=1))
    model.forecast_day(built, frame, last - timedelta(days=1), issued)  # too late, so not scored

    result = monitoring.score(built)
    assert [row["day"] for row in result["days"]] == [str(last)]
    assert result["days"][0]["mae_mw"] < 10_000

    assert client.get("/health").json()["status"] == "ok"
    assert len(client.get(f"/forecast/{last}").json()["hours"]) == 24
    assert client.get("/forecast/2020-01-01").status_code == 404
    assert client.get("/performance").json() == result


def test_rollback_returns_to_the_previous_model(paths):
    model._write_live(paths, {"promoted": ["first", "second"]})
    assert model.rollback(paths) == "first"
    with pytest.raises(model.NotEnoughData):
        model.rollback(paths)


def test_baseline_is_used_when_the_model_lacks_recent_history(paths, monkeypatch):
    day = date(2026, 12, 26)
    hours = pd.date_range(day, periods=24, freq="h")
    frame = pd.DataFrame({"hour_ist": hours, "cutoff_ist": pd.Timestamp(day), "demand_2d_ago": 150_000.0})
    frame["day_mean_2d_ago"] = 150_000.0
    frame["demand_7d_ago"] = frame["day_mean_9d_ago"] = float("nan")
    monkeypatch.setattr(model, "live_model", lambda paths: (None, {"version": "live"}))
    result = model.forecast_day(paths, frame, day)
    assert result["model_version"] == "baseline: same hour two days ago"
    assert result["hours"][0]["forecast_mw"] == 150_000
