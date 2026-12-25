"""These tests use made-up replies, so they need no internet and no API key."""

import json
from datetime import date

import pytest
import requests

from demand_platform.config import REGIONS
from demand_platform.http import FetchError
from demand_platform.sources import WEATHER_VARIABLES, fetch_demand, fetch_weather

DAY = date(2026, 12, 23)
REGION = REGIONS["NYIS"]
KEY = "secret-key-123"


class FakeSession:
    """Stands in for requests.Session and returns the reply we give it."""

    def __init__(self, body, status=200):
        self.body, self.status = body, status

    def get(self, url, params, timeout):
        self.params = params
        response = requests.Response()
        response.status_code = self.status
        response._content = json.dumps(self.body).encode()
        return response


def eia_body(rows, total=None):
    return {"response": {"total": str(len(rows) if total is None else total), "data": rows}}


def eia_rows(hours=24):
    return [
        {"period": f"2026-12-23T{hour:02d}", "type": kind, "value": str(15000 + hour)}
        for hour in range(hours)
        for kind in ("D", "DF")
    ]


def weather_body(**extra):
    hourly = {name: [1.5] * 24 for name in WEATHER_VARIABLES}
    hourly["time"] = [f"2026-12-23T{hour:02d}:00" for hour in range(24)]
    return {"hourly": hourly, **extra}


def test_complete_day_has_no_warnings():
    session = FakeSession(eia_body(eia_rows()))
    fetched = fetch_demand(session, REGION, DAY, KEY)
    assert len(fetched.content) == 48
    assert fetched.warnings == []
    assert (session.params["start"], session.params["end"]) == ("2026-12-23T00", "2026-12-23T23")


def test_missing_hours_are_reported():
    fetched = fetch_demand(FakeSession(eia_body(eia_rows(hours=20))), REGION, DAY, KEY)
    assert "demand: 20 of 24 hours have a value" in fetched.warnings


def test_row_order_does_not_look_like_a_revision():
    rows = eia_rows()
    one = fetch_demand(FakeSession(eia_body(rows)), REGION, DAY, KEY)
    two = fetch_demand(FakeSession(eia_body(rows[::-1])), REGION, DAY, KEY)
    assert one.content == two.content


@pytest.mark.parametrize(
    "body", [eia_body([]), eia_body(eia_rows(), total=9999), {"unexpected": True}]
)
def test_untrustworthy_demand_reply_is_rejected(body):
    with pytest.raises(FetchError):
        fetch_demand(FakeSession(body), REGION, DAY, KEY)


def test_key_is_removed_from_saved_reply():
    body = eia_body(eia_rows()) | {"request": {"params": {"api_key": KEY}}}
    fetched = fetch_demand(FakeSession(body), REGION, DAY, KEY)
    assert KEY not in json.dumps(fetched.payload)


def test_key_is_removed_from_errors():
    class BrokenSession:
        def get(self, url, params, timeout):
            raise requests.ConnectionError(f"could not open {url}?api_key={params['api_key']}")

    for session in (BrokenSession(), FakeSession({"error": f"bad key {KEY}"}, status=403)):
        with pytest.raises(FetchError) as caught:
            fetch_demand(session, REGION, DAY, KEY)
        assert KEY not in str(caught.value)


def test_weather_ignores_fields_that_change_on_every_call():
    one = fetch_weather(FakeSession(weather_body(generationtime_ms=0.1)), REGION, DAY)
    two = fetch_weather(FakeSession(weather_body(generationtime_ms=0.9)), REGION, DAY)
    assert one.content == two.content
    assert one.payload != two.payload


def test_weather_without_any_values_is_rejected():
    body = weather_body()
    for name in WEATHER_VARIABLES:
        body["hourly"][name] = [None] * 24
    with pytest.raises(FetchError):
        fetch_weather(FakeSession(body), REGION, DAY)
