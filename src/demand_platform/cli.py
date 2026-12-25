"""Commands you can run:

    python -m demand_platform fetch --source weather --date 2026-12-23
    python -m demand_platform history --source weather --date 2026-12-23
    python -m demand_platform daily
"""

import argparse
import sys
from datetime import date, datetime, timedelta, timezone

from demand_platform.config import RAW_DIR, REGIONS, ConfigError, Region, eia_api_key
from demand_platform.http import FetchError, make_session
from demand_platform.sources import fetch_demand, fetch_weather
from demand_platform.storage import RawStore

SOURCES = ["demand", "weather"]
RECHECK_DAYS = 7  # the daily job looks at recent days again, because values get revised


def yesterday_utc() -> date:
    """The last complete UTC day. In India, a UTC day ends at 5:30 a.m."""
    return datetime.now(timezone.utc).date() - timedelta(days=1)


def days_to_fetch(saved: set[date], last_day: date, recheck: int = RECHECK_DAYS) -> list[date]:
    """Recent days to check for revisions, plus any gap left while the laptop was off."""
    days = {last_day - timedelta(days=n) for n in range(recheck)}
    if saved:
        day = min(saved)
        while day <= last_day:
            if day not in saved:
                days.add(day)
            day += timedelta(days=1)
    return sorted(days)


def fetch_and_save(session, store: RawStore, source: str, region: Region, day: date) -> None:
    if source == "demand":
        fetched = fetch_demand(session, region, day, eia_api_key())
    else:
        fetched = fetch_weather(session, region, day)

    first_time = not store.versions(source, region.code, day)
    path = store.save(source, region.code, day, fetched.payload, fetched.content)
    if path is None:
        result = "no change, nothing saved"
    elif first_time:
        result = f"saved {path.name}"
    else:
        result = f"data changed, saved new version {path.name}"
    print(f"{source} {region.code} {day}: {result}")
    for warning in fetched.warnings:
        print(f"  warning: {warning}")


def run_fetches(session, store: RawStore, jobs: list[tuple[str, Region, date]]) -> int:
    """Run every job. One failure is reported but does not stop the others."""
    failures = 0
    not_configured: set[str] = set()
    for source, region, day in jobs:
        if source in not_configured:
            continue
        try:
            fetch_and_save(session, store, source, region, day)
        except ConfigError as error:
            not_configured.add(source)  # every other day would fail the same way
            failures += 1
            print(f"{source}: {error}", file=sys.stderr)
        except FetchError as error:
            failures += 1
            print(f"{source} {region.code} {day}: FAILED. {error}", file=sys.stderr)
    return 1 if failures else 0  # a non-zero exit code tells a scheduler it failed


def show_history(store: RawStore, source: str, region: Region, day: date) -> int:
    versions = store.versions(source, region.code, day)
    print(f"{source} {region.code} {day}: {len(versions)} version(s)")
    for path in versions:
        print(f"  {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m demand_platform")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("fetch", "fetch one day"),
        ("history", "list the saved versions of one day"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--source", choices=SOURCES, required=True)
        command.add_argument("--region", choices=sorted(REGIONS), default="NYIS")
        command.add_argument("--date", type=date.fromisoformat, required=True, help="YYYY-MM-DD, in UTC")
    commands.add_parser("daily", help="recheck recent days and fill gaps, for both sources")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store = RawStore(RAW_DIR)

    if args.command == "history":
        return show_history(store, args.source, REGIONS[args.region], args.date)

    if args.command == "fetch":
        if args.date > yesterday_utc():
            parser.error(f"that UTC day is not over yet; the latest you can fetch is {yesterday_utc()}")
        jobs = [(args.source, REGIONS[args.region], args.date)]
    else:
        jobs = [
            (source, region, day)
            for source in SOURCES
            for region in REGIONS.values()
            for day in days_to_fetch(store.saved_days(source, region.code), yesterday_utc())
        ]
    return run_fetches(make_session(), store, jobs)
