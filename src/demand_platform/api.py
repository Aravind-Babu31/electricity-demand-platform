"""Read-only API over saved forecasts.

It reads small JSON files instead of the DuckDB file, because DuckDB does not let
another process read a database while the pipeline is writing to it.

Run: python -m uvicorn demand_platform.api:app
Docs: http://127.0.0.1:8000/docs
"""

import json
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException

from demand_platform.config import get_paths

app = FastAPI(title="India electricity demand forecast")


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/health")
def health() -> dict:
    """Which model is live, and which day was forecast last? No model means a baseline is used."""
    paths = get_paths()
    live = paths.models / "live.json"
    promoted = _read(live)["promoted"] if live.exists() else []
    days = sorted(folder.name.removeprefix("day=") for folder in paths.forecasts.glob("day=*"))
    return {
        "status": "ok" if days else "not ready",
        "model_version": promoted[-1] if promoted else None,
        "latest_forecast_day": days[-1] if days else None,
    }


@app.get("/forecast/{day}")
def forecast(day: date) -> dict:
    """The newest saved forecast for one day, by hour, in IST."""
    files = sorted((get_paths().forecasts / f"day={day.isoformat()}").glob("*.json"))
    if not files:
        raise HTTPException(404, f"No forecast saved for {day}")
    return _read(files[-1])


@app.get("/performance")
def performance() -> dict:
    """How past forecasts compared with actual demand."""
    path = get_paths().monitoring / "scores.json"
    if not path.exists():
        raise HTTPException(404, "No forecasts have been scored yet")
    return _read(path)
