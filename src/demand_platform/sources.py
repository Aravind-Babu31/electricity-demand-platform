"""The two data sources. Each one fetches a single UTC day for a single region.

Both return a Fetched object with two views of the same reply:
  payload: the API's JSON as received (minus the key), which we save
  content: only the data values, which we compare to spot real changes
"""

from dataclasses import dataclass
from datetime import date

import requests

from demand_platform.config import Region
from demand_platform.http import FetchError, get_json

EIA_URL = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
EIA_MAX_ROWS = 5000  # EIA's limit for one JSON reply

WEATHER_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
# "_previous_day2" is the value predicted 48 hours before the hour it describes.
# A forecast made today for tomorrow may only use values that already existed today,
# so day2 is the safe one for training. Day1 is kept to show the difference.
WEATHER_VARIABLES = [
    "temperature_2m",
    "temperature_2m_previous_day1",
    "temperature_2m_previous_day2",
]

HOURS_IN_DAY = 24  # always true, because we work in UTC, which has no clock changes


@dataclass(frozen=True)
class Fetched:
    payload: dict
    content: object
    warnings: list[str]


def fetch_demand(
    session: requests.Session, region: Region, day: date, api_key: str
) -> Fetched:
    """Get actual demand (D) and the operator's day-ahead forecast (DF)."""
    params = {
        "api_key": api_key,
        "frequency": "hourly",  # UTC. EIA labels each hour by when it ends.
        "data[0]": "value",
        "facets[respondent][]": region.code,
        "facets[type][]": ["D", "DF"],
        "start": f"{day.isoformat()}T00",
        "end": f"{day.isoformat()}T23",
        "sort[0][column]": "period",
        "sort[0][direction]": "asc",
        "offset": 0,
        "length": EIA_MAX_ROWS,
    }
    payload = get_json(session, EIA_URL, params, secret=api_key)

    try:
        rows = payload["response"]["data"]
        total = int(payload["response"]["total"])  # EIA may send this as text
        # Sorting means a different row order is not mistaken for a revision.
        content = sorted(
            [row["type"], row["period"], row["value"]] for row in rows
        )
    except (KeyError, TypeError, ValueError):
        raise FetchError("EIA reply does not have the expected structure") from None

    if not rows:
        raise FetchError(f"EIA has no rows for {region.code} on {day}")
    if total != len(rows):
        raise FetchError(f"EIA has {total} rows but sent {len(rows)}")

    warnings = []
    for code, label in (("D", "demand"), ("DF", "day-ahead forecast")):
        hours = {
            period for kind, period, value in content if kind == code and value is not None
        }
        if len(hours) < HOURS_IN_DAY:
            warnings.append(f"{label}: {len(hours)} of {HOURS_IN_DAY} hours have a value")
    return Fetched(payload, content, warnings)


def fetch_weather(session: requests.Session, region: Region, day: date) -> Fetched:
    """Get the temperature as it was forecast one and two days earlier. No key needed."""
    params = {
        "latitude": region.latitude,
        "longitude": region.longitude,
        "hourly": ",".join(WEATHER_VARIABLES),
        "start_date": day.isoformat(),
        "end_date": day.isoformat(),
        "timezone": "GMT",
    }
    payload = get_json(session, WEATHER_URL, params)

    try:
        hourly = payload["hourly"]
        # Compare only the values. The reply also has "generationtime_ms", which
        # differs on every call and would make every fetch look like a revision.
        content = {name: hourly[name] for name in ["time", *WEATHER_VARIABLES]}
        value_counts = {
            name: sum(value is not None for value in hourly[name])
            for name in WEATHER_VARIABLES
        }
    except (KeyError, TypeError):
        raise FetchError("Weather reply does not have the expected structure") from None

    if not any(value_counts.values()):
        raise FetchError(f"No weather values for {region.code} on {day}")

    warnings = [
        f"{name}: {count} of {HOURS_IN_DAY} hours have a value"
        for name, count in value_counts.items()
        if count < HOURS_IN_DAY
    ]
    return Fetched(payload, content, warnings)
