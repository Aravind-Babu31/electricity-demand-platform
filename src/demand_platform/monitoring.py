"""Score past forecasts once actual demand arrives, and warn if quality drops."""

import json
from datetime import datetime

import pandas as pd

from demand_platform.config import IST, Paths
from demand_platform.model import errors, live_model
from demand_platform.storage import write_atomically
from demand_platform.warehouse import query

RECENT_DAYS = 7
WARNING_RATIO = 1.5


def forecasts_made_in_time(paths: Paths) -> dict[str, dict]:
    """The last forecast issued before each day began. Later ones do not count."""
    chosen = {}
    for path in sorted(paths.forecasts.glob("day=*/*.json")):
        forecast = json.loads(path.read_text(encoding="utf-8"))
        start = datetime.fromisoformat(forecast["day"]).replace(tzinfo=IST)
        if datetime.fromisoformat(forecast["issued_at"]) < start:
            chosen[forecast["day"]] = forecast
    return chosen


def score(paths: Paths) -> dict:
    actuals = query(
        paths, "select hour_ist, clean_demand_mw from demand_hourly where clean_demand_mw is not null"
    ).set_index("hour_ist")["clean_demand_mw"]

    days = []
    for day, forecast in forecasts_made_in_time(paths).items():
        hours = pd.DataFrame(forecast["hours"])
        hours["actual"] = pd.to_datetime(hours["hour_ist"]).map(actuals)
        hours = hours.dropna(subset=["actual"])
        if hours.empty:
            continue  # the actual demand is not published yet
        row = {"day": day, "hours": len(hours), "model_version": forecast["model_version"]}
        row |= errors(hours["actual"], hours["forecast_mw"])
        compared = hours.dropna(subset=["same_hour_last_week_mw"])
        if len(compared):
            row["last_week_mae_mw"] = errors(
                compared["actual"], compared["same_hour_last_week_mw"].astype(float)
            )["mae_mw"]
        days.append(row)

    result = {"status": "collecting", "days": days}
    live = live_model(paths)
    if live and len(days) >= RECENT_DAYS:
        recent = sum(row["mae_mw"] for row in days[-RECENT_DAYS:]) / RECENT_DAYS
        expected = live[1]["holdout"]["model"]["mae_mw"]
        result |= {
            "recent_mae_mw": round(recent, 1),
            "expected_mae_mw": expected,
            "status": "warning" if recent > WARNING_RATIO * expected else "ok",
        }
    write_atomically(paths.monitoring / "scores.json", json.dumps(result, indent=2).encode())
    return result
