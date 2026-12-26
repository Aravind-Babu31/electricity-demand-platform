"""Baselines, backtest, training and promotion of the day-ahead demand model."""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from demand_platform.config import Paths, now_ist
from demand_platform.storage import write_atomically
from demand_platform.warehouse import query

# Simple forecasts that the model has to beat. They use only the features table.
BASELINES = {
    "same hour last week": lambda f: f["demand_7d_ago"],
    "same hour two days ago": lambda f: f["demand_2d_ago"],
    "last week, scaled to recent level": lambda f: (
        f["demand_7d_ago"] * f["day_mean_2d_ago"] / f["day_mean_9d_ago"]
    ),
}
FALLBACK = "same hour two days ago"

NOT_FEATURES = {"hour_ist", "cutoff_ist", "target_mw", "day_mean_2d_ago"}
SETTINGS = {
    "objective": "l1",  # matches the error we report, and is less swayed by outliers
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_data_in_leaf": 50,
    "seed": 1,
    "deterministic": True,
    "force_row_wise": True,
    "verbose": -1,
}
ROUNDS = 400
HOLDOUT_DAYS = 28
MIN_TRAINING_HOURS = 24 * 28


class NotEnoughData(Exception):
    pass


def load_features(paths: Paths) -> pd.DataFrame:
    return query(
        paths,
        """
        select features.*, demand_hourly.clean_demand_mw as target_mw
        from features left join demand_hourly using (hour_ist)
        order by hour_ist
        """,
    )


REQUIRED = ["demand_2d_ago", "demand_7d_ago", "day_mean_2d_ago", "day_mean_9d_ago"]


def usable(frame: pd.DataFrame) -> pd.DataFrame:
    """Rows with a trusted target and every value that the baselines need.

    The model and the baselines are always compared on exactly these rows.
    """
    return frame.dropna(subset=["target_mw", *REQUIRED])


def model_inputs(frame: pd.DataFrame) -> pd.DataFrame:
    """Divide every demand column by the mean of two days ago.

    The model then learns shapes and ratios instead of megawatts. Trees cannot predict
    beyond the values they have seen, so this keeps them useful as demand grows.
    """
    inputs = frame[[name for name in frame.columns if name not in NOT_FEATURES]].astype(float)
    for name in inputs.columns:
        if name.startswith(("demand_", "day_mean_")):
            inputs[name] = inputs[name] / frame["day_mean_2d_ago"]
    return inputs


def fit(frame: pd.DataFrame) -> lgb.Booster:
    if len(frame) < MIN_TRAINING_HOURS:
        raise NotEnoughData(f"{len(frame)} usable hours; training needs {MIN_TRAINING_HOURS}")
    target = frame["target_mw"] / frame["day_mean_2d_ago"]
    return lgb.train(SETTINGS, lgb.Dataset(model_inputs(frame), target), num_boost_round=ROUNDS)


def predict(model: lgb.Booster, frame: pd.DataFrame) -> np.ndarray:
    # Asking for columns by name fails loudly if the features have changed since training.
    return model.predict(model_inputs(frame)[model.feature_name()]) * frame["day_mean_2d_ago"].to_numpy()


def errors(actual: pd.Series, forecast) -> dict[str, float]:
    difference = np.asarray(forecast) - actual.to_numpy()
    return {
        "mae_mw": round(float(np.abs(difference).mean()), 1),
        "mape_pct": round(float((np.abs(difference) / actual.to_numpy()).mean() * 100), 2),
        "bias_mw": round(float(difference.mean()), 1),
    }


def known_before(frame: pd.DataFrame, moment: pd.Timestamp) -> pd.DataFrame:
    """Rows whose actual demand was already published when the forecast was made."""
    return frame[frame["hour_ist"] < moment - timedelta(days=1)]


def compare(actual: pd.DataFrame, forecast) -> dict[str, dict[str, float]]:
    results = {"model": errors(actual["target_mw"], forecast)}
    for name, baseline in BASELINES.items():
        results[name] = errors(actual["target_mw"], baseline(actual))
    return results


def backtest(frame: pd.DataFrame, months: int) -> dict:
    """Train on the past, test on the next month, move forward, repeat."""
    rows = usable(frame)
    starts = sorted(rows["hour_ist"].dt.to_period("M").dt.start_time.unique())[-months:]
    folds, tested, forecasts = [], [], []
    for start in starts:
        test = rows[(rows["hour_ist"] >= start) & (rows["hour_ist"] < start + pd.offsets.MonthBegin(1))]
        forecast = predict(fit(known_before(rows, start)), test)
        folds.append({"month": f"{start:%Y-%m}", "hours": len(test), **compare(test, forecast)})
        tested.append(test)
        forecasts.append(forecast)
    everything = pd.concat(tested)
    return {
        "hours": len(everything),
        "overall": compare(everything, np.concatenate(forecasts)),
        "months": folds,
    }


def _read_live(paths: Paths) -> dict:
    path = paths.models / "live.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"promoted": []}


def _write_live(paths: Paths, live: dict) -> None:
    write_atomically(paths.models / "live.json", json.dumps(live, indent=2).encode())


def live_model(paths: Paths) -> tuple[lgb.Booster, dict] | None:
    promoted = _read_live(paths)["promoted"]
    if not promoted:
        return None
    folder = paths.models / promoted[-1]
    details = json.loads((folder / "details.json").read_text(encoding="utf-8"))
    return lgb.Booster(model_str=(folder / "model.txt").read_text(encoding="utf-8")), details


def rollback(paths: Paths) -> str:
    """Make the previously promoted model live again."""
    live = _read_live(paths)
    if len(live["promoted"]) < 2:
        raise NotEnoughData("there is no earlier model to go back to")
    live["promoted"].pop()
    _write_live(paths, live)
    return live["promoted"][-1]


def train(paths: Paths, frame: pd.DataFrame) -> dict:
    """Test a new model on the last four weeks, and promote it only if it earns it."""
    rows = usable(frame)
    if rows.empty:
        raise NotEnoughData("no usable hours")
    start = rows["hour_ist"].max().normalize() - timedelta(days=HOLDOUT_DAYS - 1)
    holdout = rows[rows["hour_ist"] >= start]
    results = compare(holdout, predict(fit(known_before(rows, start)), holdout))
    best_baseline = min(results[name]["mae_mw"] for name in BASELINES)
    promoted = results["model"]["mae_mw"] < best_baseline

    version = now_ist().strftime("%Y%m%dT%H%M%S")
    details = {
        "version": version,
        "promoted": promoted,
        "trained_until": str(rows["hour_ist"].max()),
        "training_hours": len(rows),
        "holdout_start": str(start),
        "holdout": results,
        "settings": {**SETTINGS, "rounds": ROUNDS},
    }
    # The holdout has done its job, so the saved model learns from all the data.
    final = fit(rows)
    folder = paths.models / version
    write_atomically(folder / "model.txt", final.model_to_string().encode())
    write_atomically(folder / "details.json", json.dumps(details, indent=2).encode())
    if promoted:
        live = _read_live(paths)
        live["promoted"].append(version)
        _write_live(paths, live)
    _track(paths, details, folder)
    return details


def _track(paths: Paths, details: dict, folder: Path) -> None:
    """Record the run in MLflow if it is installed (pip install -e ".[tracking]")."""
    try:
        import mlflow
    except ImportError:
        return
    mlflow.set_tracking_uri(f"sqlite:///{(paths.root / 'mlflow.db').as_posix()}")
    name = "demand-day-ahead"
    if mlflow.get_experiment_by_name(name) is None:
        mlflow.create_experiment(name, artifact_location=(paths.root / "mlruns").as_uri())
    mlflow.set_experiment(name)
    with mlflow.start_run(run_name=details["version"]):
        mlflow.log_params({**details["settings"], "training_hours": details["training_hours"]})
        mlflow.set_tag("promoted", details["promoted"])
        for method, values in details["holdout"].items():
            for metric, value in values.items():
                mlflow.log_metric(f"{method.replace(',', '')} {metric}", value)
        mlflow.log_artifacts(str(folder))


def forecast_day(paths: Paths, frame: pd.DataFrame, day: date, issued_at: datetime | None = None) -> dict:
    """Forecast 24 hours and save the result as a new file.

    We publish a simple baseline instead if no model is promoted, or if values are missing
    that the model always had in training. Its answer could not be trusted then.
    """
    rows = frame[frame["cutoff_ist"] == pd.Timestamp(day)]
    live = live_model(paths)
    if live and rows[REQUIRED].notna().all(axis=None):
        forecast, version = predict(live[0], rows), live[1]["version"]
    else:
        forecast, version = BASELINES[FALLBACK](rows), f"baseline: {FALLBACK}"
    if len(rows) != 24 or pd.isna(forecast).any():
        raise NotEnoughData(f"a forecast for {day} needs the demand report for {day - timedelta(days=2)}")

    issued_at = issued_at or now_ist()
    last_week = rows["demand_7d_ago"].astype(object).where(rows["demand_7d_ago"].notna(), None)
    result = {
        "day": day.isoformat(),
        "issued_at": issued_at.isoformat(),
        "model_version": version,
        "hours": [
            {
                "hour_ist": f"{hour:%Y-%m-%dT%H:%M}",
                "forecast_mw": round(float(value)),
                "same_hour_last_week_mw": None if before is None else round(before),
            }
            for hour, value, before in zip(rows["hour_ist"], forecast, last_week)
        ],
    }
    name = f"{issued_at.strftime('%Y%m%dT%H%M%S')}.json"
    path = paths.forecasts / f"day={day.isoformat()}" / name
    write_atomically(path, json.dumps(result, indent=2).encode())
    return result
