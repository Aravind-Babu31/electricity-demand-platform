"""Settings: which regions we collect, where files go, and how the API key is read."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = PROJECT_ROOT / "data" / "raw"


class ConfigError(Exception):
    """The project is not set up correctly, so retrying will not help."""


@dataclass(frozen=True)
class Region:
    code: str  # EIA's code for the grid operator
    name: str
    latitude: float  # one weather point that stands in for the whole region
    longitude: float


# Stage 1 uses one region. New York City is where much of the state's demand is,
# but one point cannot describe the weather of a whole state. That is a known limit.
REGIONS = {
    "NYIS": Region("NYIS", "New York ISO", 40.71, -74.01),
}


def eia_api_key() -> str:
    """Read the key from the environment, or from the .env file in the project folder."""
    load_dotenv(PROJECT_ROOT / ".env")
    key = os.environ.get("EIA_API_KEY", "").strip()
    if not key:
        raise ConfigError(
            "EIA_API_KEY is not set. Copy .env.example to .env and add your key."
        )
    return key
