"""Grid-India's daily PSP (Power Supply Position) report.

The Excel version has a "TimeSeries" sheet with all-India demand every 15 minutes.
This module finds and downloads reports, and turns that sheet into rows.
"""

import re
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from io import BytesIO

import python_calamine
import requests

from demand_platform.http import FetchError, request, request_json

DATASET = "psp"
SEARCH_URL = "https://webapi.grid-india.in/api/v1/file"
FILE_URL = "https://webcdn.grid-india.in/"
READINGS_PER_DAY = 96  # every 15 minutes

# File names start with the day the data is for, such as 24.12.26_NLDC_PSP_274.xls
NAME_PATTERN = re.compile(r"(\d{2})\.(\d{2})\.(\d{2})_NLDC_PSP[^/]*\.xlsx?$", re.IGNORECASE)


class ReportError(Exception):
    """The file is not a report we can read."""


def _strings(value: object) -> Iterator[str]:
    """Every piece of text anywhere inside a JSON reply."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def list_reports(session: requests.Session, year: int, month: int) -> dict[date, str]:
    """Find the Excel report of each day in one month: {day: file path}.

    This is the search the website itself uses. It is not a documented API, so it may
    change. We look for file names anywhere in the reply rather than rely on its layout.
    """
    start = year if month >= 4 else year - 1  # Indian financial year: April to March
    body = {
        "_source": "GRDW",
        "_type": "DAILY_PSP_REPORT",
        "_fileDate": f"{start}-{(start + 1) % 100:02d}",
        "_month": f"{month:02d}",
    }
    reply = request_json(session, "POST", SEARCH_URL, json=body)
    reports = {}
    for text in _strings(reply):
        match = NAME_PATTERN.search(text)
        if match and "/" in text:
            day, mon, yr = (int(part) for part in match.groups())
            try:
                reports[date(2000 + yr, mon, day)] = text
            except ValueError:
                continue  # a mistyped date in a file name
    return reports


def download_report(session: requests.Session, path: str) -> bytes:
    url = path if path.startswith("https://") else FILE_URL + path.lstrip("/")
    return request(session, "GET", url).content


def _clean(cell: object) -> str:
    return " ".join(str(cell).split()).upper()


def _number(cell: object) -> float | None:
    try:
        return float(cell)
    except (TypeError, ValueError):
        return None


def parse_report(data: bytes) -> tuple[date, list[tuple[datetime, float | None, float | None]]]:
    """Return the day and its rows: (time in IST, demand MW, storage demand MW).

    Columns are found by their heading, so an extra column does not silently shift
    the numbers. The day comes from inside the file, because a website listing can
    point to the wrong file.
    """
    try:
        book = python_calamine.CalamineWorkbook.from_filelike(BytesIO(data))
    except Exception as error:  # calamine raises several types for a damaged file
        raise ReportError(f"not a readable Excel file ({error})") from error
    sheet = next((s for s in book.sheet_names if s.strip().upper() == "TIMESERIES"), None)
    if sheet is None:
        raise ReportError("no TimeSeries sheet, so it has no 15-minute demand")
    rows = book.get_sheet_by_name(sheet).to_python()

    reported = None
    header = None
    for index, row in enumerate(rows):
        labels = [_clean(cell) for cell in row]
        if any(label.startswith("DATE OF REPORTING") for label in labels):
            for cell in row:
                if isinstance(cell, date):  # includes datetime
                    reported = date(cell.year, cell.month, cell.day)
                else:
                    try:
                        reported = datetime.strptime(str(cell).strip(), "%d-%b-%Y").date()
                    except ValueError:
                        continue
        if labels and labels[0] == "TIME":
            header = (index, labels)
            break
    if reported is None or header is None:
        raise ReportError("the TimeSeries sheet has no report date or no heading row")
    day = reported - timedelta(days=1)  # each report describes the previous day

    index, labels = header
    demand = next((i for i, label in enumerate(labels) if label.startswith("DEMAND MET")), None)
    storage = next((i for i, label in enumerate(labels) if label.startswith("STORAGE DEMAND")), None)
    if demand is None:
        raise ReportError("the TimeSeries sheet has no demand column")

    readings = []
    for row in rows[index + 1 :]:
        match = re.match(r"^(\d{1,2}):(\d{2})", str(row[0]).strip())
        if match:
            moment = datetime(day.year, day.month, day.day, int(match[1]), int(match[2]))
            readings.append(
                (moment, _number(row[demand]), _number(row[storage]) if storage is not None else None)
            )
    if not readings:
        raise ReportError("the TimeSeries sheet has no readings")
    return day, readings


def fetch_day(session: requests.Session, listing: dict[date, str], day: date) -> bytes:
    """Download one day and check that the file really is for that day."""
    if day not in listing:
        raise FetchError("not published yet")
    data = download_report(session, listing[day])
    try:
        actual, _ = parse_report(data)
    except ReportError as error:
        raise FetchError(str(error)) from error
    if actual != day:
        raise FetchError(f"the listed file is for {actual}, so it was not saved")
    return data
