"""Load raw files into DuckDB, then let dbt build the clean tables.

The raw tables are rebuilt from the files on every run. The data is small, and a full
rebuild means a rerun always gives the same result, with no half-updated state.
"""

import json
import os
import subprocess
import sys

import duckdb
import holidays
import pandas as pd

from demand_platform import grid_india, weather
from demand_platform.config import CITIES, DBT_DIR, IST, Paths, now_ist
from demand_platform.history import read_history
from demand_platform.storage import RawStore


def _demand_readings(store: RawStore) -> pd.DataFrame:
    rows = []
    for version in store.versions(grid_india.DATASET):
        day, readings = grid_india.parse_report(version.path.read_bytes())
        fetched = version.fetched_at.astimezone(IST).replace(tzinfo=None)
        rows += [(version.path.name, day, fetched, *reading) for reading in readings]
    return pd.DataFrame(
        rows, columns=["file_name", "day_ist", "fetched_at_ist", "reading_ist", "demand_mw", "storage_mw"]
    )


def _weather(store: RawStore) -> pd.DataFrame:
    rows = []
    for city in CITIES:
        for version in store.versions(weather.dataset(city)):
            document = json.loads(version.path.read_text(encoding="utf-8"))
            fetched = version.fetched_at.astimezone(IST).replace(tzinfo=None)
            for moment, *values in zip(document["time"], *(document[v] for v in weather.VARIABLES)):
                rows.append((city.name, fetched, pd.Timestamp(moment), *values))
    return pd.DataFrame(
        rows, columns=["city", "fetched_at_ist", "valid_at_utc", "temperature_c", "humidity_pct"]
    )


def _history(paths: Paths) -> pd.DataFrame:
    files = sorted(p for p in (paths.raw / "history").glob("*") if p.suffix in {".csv", ".xlsx"})
    if not files:
        return pd.DataFrame(columns=["hour_ist", "demand_mw"])
    return pd.concat([read_history(path) for path in files], ignore_index=True)


def _holidays() -> pd.DataFrame:
    calendar = holidays.country_holidays("IN", years=range(2023, now_ist().year + 2))
    return pd.DataFrame(sorted(calendar.items()), columns=["day_ist", "holiday_name"])


# Types are written out so that an empty source still gives a correct empty table.
TABLES = {
    "demand_history": "hour_ist TIMESTAMP, demand_mw DOUBLE",
    "demand_readings": (
        "file_name VARCHAR, day_ist DATE, fetched_at_ist TIMESTAMP, "
        "reading_ist TIMESTAMP, demand_mw DOUBLE, storage_mw DOUBLE"
    ),
    "weather": (
        "city VARCHAR, fetched_at_ist TIMESTAMP, valid_at_utc TIMESTAMP, "
        "temperature_c DOUBLE, humidity_pct DOUBLE"
    ),
    "holidays": "day_ist DATE, holiday_name VARCHAR",
}


def load(paths: Paths) -> dict[str, int]:
    store = RawStore(paths.raw)
    frames = {
        "demand_history": _history(paths),
        "demand_readings": _demand_readings(store),
        "weather": _weather(store),
        "holidays": _holidays(),
    }
    paths.root.mkdir(parents=True, exist_ok=True)
    counts = {}
    with duckdb.connect(str(paths.warehouse), config={"memory_limit": "2GB"}) as db:
        db.execute("BEGIN")  # all tables change together, or none do
        db.execute("CREATE SCHEMA IF NOT EXISTS raw")
        for name, columns in TABLES.items():
            frame = frames[name]
            db.execute(f"CREATE OR REPLACE TABLE raw.{name} ({columns})")
            if len(frame):
                db.register("incoming", frame)
                db.execute(f"INSERT INTO raw.{name} SELECT * FROM incoming")
                db.unregister("incoming")
            counts[name] = len(frame)
        db.execute("COMMIT")
    return counts


def run_dbt(paths: Paths) -> None:
    """Build every dbt model and run its tests. Raises if anything fails.

    dbt runs as a separate process, because it would otherwise keep the DuckDB file
    open and block the steps that follow.
    """
    command = [
        sys.executable, "-c", "from dbt.cli.main import cli; cli()", "build", "--quiet",
        "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR),
    ]
    environment = {**os.environ, "DEMAND_WAREHOUSE": str(paths.warehouse)}
    if subprocess.run(command, env=environment).returncode != 0:
        raise RuntimeError("dbt build failed. See the messages above.")


def query(paths: Paths, sql: str, parameters: list | None = None) -> pd.DataFrame:
    with duckdb.connect(str(paths.warehouse), read_only=True) as db:
        return db.execute(sql, parameters or []).df()
