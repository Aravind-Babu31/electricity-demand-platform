"""These tests use made-up replies, so they need no internet."""

import json
from datetime import date

import pytest
import requests
from conftest import report_bytes

from demand_platform import cli, grid_india, weather
from demand_platform.config import CITIES
from demand_platform.http import FetchError, make_session
from demand_platform.storage import RawStore

DAY = date(2026, 12, 24)


class FakeSession:
    """Returns prepared replies by matching part of the URL."""

    def __init__(self, replies):
        self.replies = replies

    def request(self, method, url, timeout, **kwargs):
        self.sent = kwargs
        response = requests.Response()
        for part, body in self.replies.items():
            if part in url:
                response.status_code = 200
                response._content = body if isinstance(body, bytes) else json.dumps(body).encode()
                return response
        response.status_code = 404
        response._content = b"not found"
        return response


def test_retries_are_short_even_if_the_server_asks_for_a_long_wait():
    retry = make_session().get_adapter("https://example.com").max_retries
    assert retry.respect_retry_after_header is False
    assert retry.total == 4


def test_report_is_read_by_heading_and_dated_from_inside_the_file():
    day, readings = grid_india.parse_report(report_bytes(DAY))
    assert day == DAY
    assert len(readings) == grid_india.READINGS_PER_DAY
    assert readings[0][1:] == (100_000, 5)
    assert readings[-1][0].strftime("%d %H:%M") == "24 23:45"


@pytest.mark.parametrize(
    "data",
    [b"<html>blocked</html>", report_bytes(DAY, sheet="MOP_E"), report_bytes(DAY, header="SOMETHING NEW")],
)
def test_unreadable_report_is_rejected(data):
    with pytest.raises(grid_india.ReportError):
        grid_india.parse_report(data)


def test_listing_uses_the_financial_year_and_skips_pdfs():
    session = FakeSession({"api/v1/file": {"retData": [
        {"FilePath": "files/2027/01/05.01.27_NLDC_PSP_9.xls"},
        {"FilePath": "files/2027/01/06.01.27_NLDC_PSP_10.pdf"},
    ]}})
    reports = grid_india.list_reports(session, 2027, 1)
    assert list(reports) == [date(2027, 1, 5)]
    assert (session.sent["json"]["_fileDate"], session.sent["json"]["_month"]) == ("2026-27", "01")


def test_report_for_the_wrong_day_is_not_saved():
    session = FakeSession({"wrong.xls": report_bytes(date(2026, 12, 1))})
    with pytest.raises(FetchError, match="2026-12-01"):
        grid_india.fetch_day(session, {DAY: "files/wrong.xls"}, DAY)


def test_one_missing_report_does_not_stop_the_others(tmp_path):
    session = FakeSession({
        "api/v1/file": {"path": "files/24.12.26_NLDC_PSP_274.xls"},
        "24.12.26": report_bytes(DAY),
    })
    store = RawStore(tmp_path)
    assert cli.fetch_reports(session, store, [date(2026, 12, 23), DAY], pause=0) == 1
    assert store.saved_days("psp") == {DAY}


def test_weather_is_split_by_day_and_empty_days_are_skipped():
    hours = [f"2026-12-{day}T{hour:02d}:00" for day in (24, 25) for hour in range(24)]
    values = [20.5] * 24 + [None] * 24
    session = FakeSession({"open-meteo": {"hourly": {"time": hours} | {v: values for v in weather.VARIABLES}}})
    days = weather.fetch_range(session, CITIES[0], DAY, date(2026, 12, 25))
    assert list(days) == [DAY]
    assert len(json.loads(days[DAY])["time"]) == 24


def test_weather_error_reply_is_rejected():
    with pytest.raises(FetchError):
        weather.fetch_range(FakeSession({"open-meteo": {"unexpected": 1}}), CITIES[0], DAY, DAY)


def test_daily_run_looks_for_missed_days_and_rechecks_recent_ones():
    last = date(2026, 12, 31)
    saved = set(cli.days_between(date(2026, 12, 1), last)) - {date(2026, 12, 10)}
    days = cli.days_to_check(saved, last)
    assert days == [date(2026, 12, 10), *cli.days_between(date(2026, 12, 25), last)]
