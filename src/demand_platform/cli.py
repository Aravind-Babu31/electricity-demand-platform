"""Commands. Run "python -m demand_platform --help" for the list."""

import argparse
import json
import shutil
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from demand_platform import grid_india, model, monitoring, warehouse, weather
from demand_platform.config import CITIES, PROJECT_ROOT, Paths, get_paths, now_ist
from demand_platform.history import read_history
from demand_platform.http import FetchError, make_session
from demand_platform.storage import RawStore

RECHECK_DAYS = 7  # look at recent days again, because values can be corrected
CATCH_UP_DAYS = 30  # how far back the daily run looks for days that were missed
RETRAIN_AFTER_DAYS = 30


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def days_to_check(saved: set[date], last_day: date) -> list[date]:
    """Recent days, plus older days missed while the laptop was off."""
    return [
        day
        for day in days_between(last_day - timedelta(days=CATCH_UP_DAYS - 1), last_day)
        if day not in saved or (last_day - day).days < RECHECK_DAYS
    ]


def fetch_reports(session, store: RawStore, days: list[date], pause: float = 1.0) -> int:
    """Download the reports for these days. Returns the number of failures."""
    failures = 0
    listings: dict[tuple[int, int], dict[date, str]] = {}
    for day in days:
        month = (day.year, day.month)
        try:
            if month not in listings:
                listings[month] = {}  # if the search fails, do not repeat it for each day
                listings[month] = grid_india.list_reports(session, *month)
            data = grid_india.fetch_day(session, listings[month], day)
            path = store.save(grid_india.DATASET, day, data, Path(listings[month][day]).suffix.lower())
            print(f"report {day}: {f'saved {path.name}' if path else 'no change'}")
            time.sleep(pause)  # be gentle with a public website
        except FetchError as error:
            failures += 1
            print(f"report {day}: {error}", file=sys.stderr)
    return failures


def fetch_weather(
    session, store: RawStore, start: date, end: date, only_missing: bool, pause: float = 1.0
) -> int:
    failures = 0
    for city in CITIES:
        dataset = weather.dataset(city)
        saved = store.saved_days(dataset) if only_missing else set()
        for first, last in weather.split_range([d for d in days_between(start, end) if d not in saved]):
            try:
                days = weather.fetch_range(session, city, first, last)
            except FetchError as error:
                failures += 1
                print(f"weather {city.name} {first} to {last}: {error}", file=sys.stderr)
                continue
            new = sum(store.save(dataset, day, data, ".json") is not None for day, data in days.items())
            print(f"weather {city.name} {first} to {last}: {len(days)} days received, {new} new or changed")
            time.sleep(pause)  # quick repeated calls get "too many concurrent requests"
    return failures


def import_reports(store: RawStore, files: list[Path]) -> int:
    """Save reports that were downloaded by hand."""
    failures = 0
    for file in files:
        try:
            day, _ = grid_india.parse_report(file.read_bytes())
        except (OSError, grid_india.ReportError) as error:
            failures += 1
            print(f"{file.name}: {error}", file=sys.stderr)
            continue
        path = store.save(grid_india.DATASET, day, file.read_bytes(), file.suffix.lower())
        print(f"{file.name}: demand for {day}, {'saved' if path else 'already saved'}")
    return failures


def build(paths: Paths) -> None:
    counts = warehouse.load(paths)
    print("loaded rows: " + ", ".join(f"{name} {count:,}" for name, count in counts.items()))
    warehouse.run_dbt(paths)
    issues = warehouse.query(
        paths, "select quality_issue, sum(hours) as hours from quality_daily group by 1 order by 1"
    )
    print("tables built and tested. Hours with a problem: " + (
        ", ".join(f"{row.quality_issue} {row.hours:.0f}" for row in issues.itertuples()) or "none"
    ))


def print_comparison(results: dict[str, dict[str, float]]) -> None:
    print(f"  {'method':<36}{'MAE (MW)':>10}{'MAPE (%)':>10}{'bias (MW)':>11}")
    for name, values in results.items():
        print(f"  {name:<36}{values['mae_mw']:>10,.0f}{values['mape_pct']:>10.2f}{values['bias_mw']:>11,.0f}")


def run_backtest(paths: Paths, months: int) -> None:
    result = model.backtest(model.load_features(paths), months)
    for fold in result["months"]:
        print(f"  {fold['month']}: model MAE {fold['model']['mae_mw']:,.0f} MW over {fold['hours']} hours")
    print(f"All {result['hours']:,} tested hours:")
    print_comparison(result["overall"])
    path = paths.monitoring / "backtest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")


def run_train(paths: Paths) -> None:
    details = model.train(paths, model.load_features(paths))
    print(f"model {details['version']}, tested from {details['holdout_start'][:10]}:")
    print_comparison(details["holdout"])
    print("  promoted" if details["promoted"] else "  NOT promoted: it did not beat the best baseline")


def run_forecast(paths: Paths, day: date) -> None:
    result = model.forecast_day(paths, model.load_features(paths), day)
    peak = max(result["hours"], key=lambda hour: hour["forecast_mw"])
    print(f"forecast for {day}: peak {peak['forecast_mw']:,} MW in the hour from {peak['hour_ist'][-5:]} IST")
    print(f"  made by {result['model_version']}")


def run_score(paths: Paths) -> None:
    result = monitoring.score(paths)
    print(f"scored {len(result['days'])} day(s), status: {result['status']}")


def needs_training(paths: Paths) -> bool:
    live = model.live_model(paths)
    if live is None:
        return True
    trained = date.fromisoformat(live[1]["trained_until"][:10])
    return (now_ist().date() - trained).days > RETRAIN_AFTER_DAYS


def update_reports(paths: Paths) -> int:
    store = RawStore(paths.raw)
    days = days_to_check(store.saved_days(grid_india.DATASET), now_ist().date() - timedelta(days=1))
    return fetch_reports(make_session(), store, days)


def update_weather(paths: Paths) -> int:
    today = now_ist().date()
    start, end = today - timedelta(days=CATCH_UP_DAYS), today + timedelta(days=1)
    return fetch_weather(make_session(), RawStore(paths.raw), start, end, only_missing=False)


def train_if_due(paths: Paths) -> None:
    if needs_training(paths):
        run_train(paths)
    else:
        print("the live model is recent enough")


def daily(paths: Paths) -> int:
    """Everything the schedule runs. A failed download does not stop the later steps."""
    failures = update_reports(paths) + update_weather(paths)
    build(paths)
    run_score(paths)
    train_if_due(paths)
    run_forecast(paths, now_ist().date() + timedelta(days=1))
    return min(failures, 1)


def demo(paths: Paths) -> int:
    """Run the whole pipeline on the small sample in this repository, with no internet."""
    shutil.rmtree(paths.root, ignore_errors=True)
    folder = paths.raw / "history"
    folder.mkdir(parents=True)
    shutil.copy(PROJECT_ROOT / "sample" / "history_sample.csv", folder)
    build(paths)
    run_backtest(paths, months=2)
    run_train(paths)
    run_forecast(paths, date(2025, 6, 26))  # the sample ends on 24 June 2025
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m demand_platform")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("demo", help="run everything on the small sample, with no internet")
    commands.add_parser("daily", help="fetch, build, score, retrain if due, and forecast tomorrow")

    command = commands.add_parser("import-history", help="add the downloaded history file")
    command.add_argument("file", type=Path)
    command = commands.add_parser("import-report", help="add Grid-India Excel reports downloaded by hand")
    command.add_argument("files", type=Path, nargs="+")

    for name, text in (
        ("fetch-reports", "download Grid-India reports for a range of days"),
        ("fetch-weather", "download past weather forecasts for a range of days"),
    ):
        command = commands.add_parser(name, help=text + " (days already saved are skipped)")
        command.add_argument("--start", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
        command.add_argument("--end", type=date.fromisoformat, required=True, help="YYYY-MM-DD")

    commands.add_parser("update-reports", help="download recent, missed and corrected reports")
    commands.add_parser("update-weather", help="download recent weather forecasts")
    commands.add_parser("build", help="load raw files and build the tables with dbt")
    command = commands.add_parser("backtest", help="compare the model with simple forecasts")
    command.add_argument("--months", type=int, default=6)
    commands.add_parser("train", help="train a model and promote it if it beats the baselines")
    commands.add_parser("train-if-due", help="train only if the live model is old or missing")
    commands.add_parser("rollback", help="go back to the previously promoted model")
    command = commands.add_parser("forecast", help="forecast one day (default: tomorrow)")
    command.add_argument("--date", type=date.fromisoformat, help="YYYY-MM-DD")
    commands.add_parser("score", help="compare past forecasts with actual demand")
    command = commands.add_parser("versions", help="list the saved reports of one day")
    command.add_argument("--date", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    return parser


def run(args: argparse.Namespace) -> int:
    paths = get_paths()
    store = RawStore(paths.raw)
    match args.command:
        case "demo":
            return demo(Paths(PROJECT_ROOT / "data-demo"))
        case "daily":
            return daily(paths)
        case "import-history":
            rows = len(read_history(args.file))  # check it before keeping it
            folder = paths.raw / "history"
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy(args.file, folder / f"history{args.file.suffix}")
            print(f"history saved: {rows:,} hours")
        case "import-report":
            return min(import_reports(store, args.files), 1)
        case "fetch-reports":
            saved = store.saved_days(grid_india.DATASET)
            days = [day for day in days_between(args.start, args.end) if day not in saved]
            return min(fetch_reports(make_session(), store, days), 1)
        case "fetch-weather":
            return min(fetch_weather(make_session(), store, args.start, args.end, only_missing=True), 1)
        case "update-reports":
            return min(update_reports(paths), 1)
        case "update-weather":
            return min(update_weather(paths), 1)
        case "build":
            build(paths)
        case "backtest":
            run_backtest(paths, args.months)
        case "train":
            run_train(paths)
        case "train-if-due":
            train_if_due(paths)
        case "rollback":
            print(f"live model is now {model.rollback(paths)}")
        case "forecast":
            run_forecast(paths, args.date or now_ist().date() + timedelta(days=1))
        case "score":
            run_score(paths)
        case "versions":
            versions = store.versions(grid_india.DATASET, args.date)
            print(f"{args.date}: {len(versions)} version(s)")
            for version in versions:
                print(f"  {version.path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (model.NotEnoughData, OSError, RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
