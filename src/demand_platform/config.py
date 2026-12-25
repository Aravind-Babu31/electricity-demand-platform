"""Settings: folders, time zone, cities, and when data becomes available."""

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DBT_DIR = PROJECT_ROOT / "dbt"

# India has one time zone and no clock changes, so a fixed offset is enough.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist() -> datetime:
    return datetime.now(IST)


@dataclass(frozen=True)
class Paths:
    """Every folder the pipeline writes to. The demo uses a separate root."""

    root: Path

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def warehouse(self) -> Path:
        return self.root / "warehouse.duckdb"

    @property
    def models(self) -> Path:
        return self.root / "models"

    @property
    def forecasts(self) -> Path:
        return self.root / "forecasts"

    @property
    def monitoring(self) -> Path:
        return self.root / "monitoring"


def get_paths() -> Paths:
    return Paths(Path(os.environ.get("DEMAND_DATA_DIR", PROJECT_ROOT / "data")).resolve())


@dataclass(frozen=True)
class City:
    name: str
    latitude: float
    longitude: float


# One large city in each of the five grid regions. The model sees their weather
# separately, so it can learn how much each one matters.
CITIES = [
    City("delhi", 28.61, 77.21),  # Northern
    City("mumbai", 19.08, 72.88),  # Western
    City("chennai", 13.08, 80.27),  # Southern
    City("kolkata", 22.57, 88.36),  # Eastern
    City("guwahati", 26.14, 91.74),  # North-Eastern
]
