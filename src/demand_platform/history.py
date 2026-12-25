"""The published hourly history (January 2024 to June 2025).

Kumar, Mukherjee and Kalita, Mendeley Data V2, doi 10.17632/y58jknpgs8.2, CC BY 4.0.
"""

from pathlib import Path

import pandas as pd

COLUMNS = {"Timestamp": "hour_ist", "Demand (MW)": "demand_mw"}


def read_history(path: Path) -> pd.DataFrame:
    if path.suffix == ".csv":
        frame = pd.read_csv(path, dtype=str)
    else:
        frame = pd.read_excel(path, sheet_name=0, engine="calamine", dtype=str)
    missing = set(COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f"{path.name} has no column {sorted(missing)}")
    frame = frame[list(COLUMNS)].rename(columns=COLUMNS)

    # The last six rows are a summary (minimum, average and so on), not hours.
    summary = {"Minimum", "Maximum", "Average", "Sum", "Timestamp"}
    frame = frame[~frame["hour_ist"].isin(summary)]
    # No errors="coerce" here: an unexpected row should stop the load, not vanish.
    frame["hour_ist"] = pd.to_datetime(frame["hour_ist"], format="%d-%m-%Y %H:%M:%S")
    frame["demand_mw"] = frame["demand_mw"].astype(float)
    return frame.reset_index(drop=True)
