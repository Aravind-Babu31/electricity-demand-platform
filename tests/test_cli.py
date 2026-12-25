from datetime import date

from demand_platform import cli
from demand_platform.config import REGIONS, ConfigError
from demand_platform.http import FetchError
from demand_platform.sources import Fetched
from demand_platform.storage import RawStore

REGION = REGIONS["NYIS"]


def test_daily_job_fills_gaps_and_rechecks_recent_days():
    saved = {date(2026, 12, 1), date(2026, 12, 3)}
    days = cli.days_to_fetch(saved, last_day=date(2026, 12, 6), recheck=2)
    assert days == [date(2026, 12, d) for d in (2, 4, 5, 6)]


def test_first_run_only_fetches_recent_days():
    days = cli.days_to_fetch(set(), last_day=date(2026, 12, 6), recheck=2)
    assert days == [date(2026, 12, 5), date(2026, 12, 6)]


def test_one_failed_day_does_not_stop_the_rest(tmp_path, monkeypatch):
    def fake_weather(session, region, day):
        if day.day == 1:
            raise FetchError("temporary problem")
        return Fetched({"ok": True}, [day.day], [])

    monkeypatch.setattr(cli, "fetch_weather", fake_weather)
    store = RawStore(tmp_path)
    jobs = [("weather", REGION, date(2026, 12, d)) for d in (1, 2)]
    assert cli.run_fetches(None, store, jobs) == 1
    assert store.saved_days("weather", "NYIS") == {date(2026, 12, 2)}


def test_missing_key_does_not_block_weather(tmp_path, monkeypatch, capsys):
    def no_key():
        raise ConfigError("EIA_API_KEY is not set")

    monkeypatch.setattr(cli, "eia_api_key", no_key)
    monkeypatch.setattr(cli, "fetch_weather", lambda s, r, d: Fetched({}, [1], []))
    days = [date(2026, 12, 1), date(2026, 12, 2)]
    jobs = [(source, REGION, day) for source in ("demand", "weather") for day in days]
    store = RawStore(tmp_path)
    assert cli.run_fetches(None, store, jobs) == 1
    assert store.saved_days("weather", "NYIS") == set(days)
    assert capsys.readouterr().err.count("EIA_API_KEY") == 1
