from datetime import date, datetime, timedelta
from io import BytesIO

import openpyxl
import pytest

from demand_platform.config import Paths


@pytest.fixture
def paths(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMAND_DATA_DIR", str(tmp_path))
    return Paths(tmp_path)


def report_bytes(day: date, demand=100_000, header="DEMAND\nMET¹\n(MW)", sheet="TimeSeries") -> bytes:
    """A small made-up report with the same layout as a real one."""
    book = openpyxl.Workbook()
    page = book.active
    page.title = sheet
    page.append(["Date of Reporting:", None, None, None, (day + timedelta(days=1)).strftime("%d-%b-%Y")])
    page.append(["15 Min (INSTANTANEOUS) ALL INDIA"])
    page.append(["TIME", "FREQUENCY\n(Hz)", header, "STORAGE\nDEMAND\n(MW)", "NET DEMAND MET\n(MW)"])
    page.append([None, None, "(A)", "(B)", "(K)"])
    start = datetime.combine(day, datetime.min.time())
    for n in range(96):
        time = start + timedelta(minutes=15 * n)
        value = demand(time) if callable(demand) else demand + n
        page.append([f"{time.hour}:{time:%M}", 50.0, value, 5, 1])
    page.append(["¹Demand Met: a footnote"])
    out = BytesIO()
    book.save(out)
    return out.getvalue()
