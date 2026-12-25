"""Past weather forecasts from Open-Meteo's Previous Runs API. No key is needed.

"_previous_day2" is the value predicted 48 hours before the hour it describes. We
forecast a whole day before it starts, so for its last hour a "24 hours before" value
would not exist yet. The 48-hour value always does. Using the later one would be leakage.
"""

import json
from datetime import date, timedelta

import requests

from demand_platform.config import City
from demand_platform.http import FetchError, request_json

URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
VARIABLES = ["temperature_2m_previous_day2", "relative_humidity_2m_previous_day2"]
MAX_DAYS_PER_CALL = 31


def dataset(city: City) -> str:
    return f"weather/city={city.name}"


def fetch_range(session: requests.Session, city: City, start: date, end: date) -> dict[date, bytes]:
    """Fetch a range of UTC days and split it into one small JSON document per day."""
    reply = request_json(
        session,
        "GET",
        URL,
        params={
            "latitude": city.latitude,
            "longitude": city.longitude,
            "hourly": ",".join(VARIABLES),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "timezone": "GMT",
        },
    )
    try:
        hourly = reply["hourly"]
        columns = ["time", *VARIABLES]
        rows = list(zip(*(hourly[name] for name in columns), strict=True))
    except (KeyError, TypeError, ValueError):
        raise FetchError("the weather reply does not have the expected structure") from None

    days = {}
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        selected = [row for row in rows if row[0].startswith(day.isoformat())]
        # Skip a day with no values, so that it is tried again next time.
        if any(value is not None for row in selected for value in row[1:]):
            document = {name: list(values) for name, values in zip(columns, zip(*selected))}
            days[day] = json.dumps(document, indent=1).encode()
    return days


def split_range(days: list[date]) -> list[tuple[date, date]]:
    """Group neighbouring days, so that a backfill needs few calls."""
    groups: list[list[date]] = []
    for day in sorted(days):
        if groups and day - groups[-1][-1] == timedelta(days=1) and len(groups[-1]) < MAX_DAYS_PER_CALL:
            groups[-1].append(day)
        else:
            groups.append([day])
    return [(group[0], group[-1]) for group in groups]
