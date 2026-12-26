# India Electricity Demand Platform

Forecasts India's electricity demand for each hour of tomorrow, using only data that was
known at the time.

**Why it matters.** Grid operators plan tomorrow's supply today. Forecasting too low risks
shortages. Forecasting too high wastes money on unused generation.

**What makes it hard.** Demand reports arrive the next day, can be corrected later, and
contain faulty readings. A model tested on tidy, final data looks better than it would have
been in real use. This project keeps every version of the data, so each past forecast can be
rebuilt from what was known then.

```mermaid
flowchart LR
    G[Grid-India daily report<br>15-minute demand] --> R[(Raw files<br>every version kept)]
    H[Published history<br>Jan 2024 to Jun 2025] --> R
    W[Open-Meteo<br>past weather forecasts] --> R
    R --> D[DuckDB + dbt<br>versions, quality checks, features]
    D --> M[LightGBM<br>must beat the baselines]
    M --> F[Daily forecast]
    F --> A[FastAPI]
    D --> S[Score against<br>actual demand]
    F --> S
```

## Status

| Part | State |
|---|---|
| History, report reading, versions, quality checks, model, API | Works, covered by tests |
| Download from Grid-India | Works on a Windows laptop in India. The site refused connections from a cloud server |
| Weather | Works against the live API |

## Results so far

The model was tested month by month. For each month it was trained only on earlier data.
Errors are mean absolute errors, in MW and as a share of demand.

| Method | July to December 2026 | January to June 2025 |
|---|---|---|
| **LightGBM with weather** | **5,118 MW (2.36%)** | **5,038 MW (2.55%)** |
| LightGBM without weather | not measured | 5,438 MW (2.75%) |
| Same hour two days ago | 6,709 MW (3.11%) | 6,932 MW (3.51%) |
| Last week, scaled to recent level | 8,331 MW (3.81%) | 7,590 MW (3.82%) |
| Same hour last week | 9,110 MW (4.19%) | 8,789 MW (4.41%) |
| Hours tested | 3,984 | 4,019 |

The 2026 test ends on 25 December and used all data from January 2024. The 2025 test used the
published history only.

**Error depends on the season.** In 2026 it ranged from 7,326 MW in July to 2,170 MW in December.
Demand moves less predictably in hot and rainy months, so one good month says little.

**Weather decided the first promotion.** On the last four weeks of the 2025 data, the model
without weather lost to "same hour two days ago" (7,173 MW against 7,064 MW) and was rejected.
With weather its error fell to 6,189 MW. The model trained on the full data was promoted after an
error of 2,096 MW from 27 November to 25 December 2026, against 2,690 MW for the best baseline.

These are tests on past data. Scores of live daily forecasts will come from the `score` command.

## Try it in one command

Needs Python 3.10 or newer. Uses a small sample in this repository, with no downloads or keys.

```powershell
git clone https://github.com/Aravind-Babu31/electricity-demand-platform.git
cd electricity-demand-platform
py -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m demand_platform demo
```

On Linux, use `python3` and `.venv/bin/python`.

## Run it on the full data

1. Download `January 2024- June 2025.xlsx` from [Mendeley Data](https://data.mendeley.com/datasets/y58jknpgs8/2).
2. Load it, add recent reports and weather, and build:

```powershell
.venv\Scripts\python -m demand_platform import-history "C:\path\to\January 2024- June 2025.xlsx"
.venv\Scripts\python -m demand_platform fetch-reports --start 2025-06-25 --end 2026-12-25
.venv\Scripts\python -m demand_platform fetch-weather --start 2024-01-20 --end 2026-12-25
.venv\Scripts\python -m demand_platform build
.venv\Scripts\python -m demand_platform backtest
.venv\Scripts\python -m demand_platform train
.venv\Scripts\python -m demand_platform forecast
```

Both fetch commands can take a while. A few days have no published report, so some "not published
yet" lines are normal. If a call fails, run the same command again: saved days are skipped.

After that, `daily` does everything: it fetches new, missed and corrected data, rebuilds the
tables, scores old forecasts, retrains if due and forecasts tomorrow. If a download is blocked,
save the Excel report by hand and use `import-report`.

**API:** `.venv\Scripts\python -m uvicorn demand_platform.api:app`, then open
http://127.0.0.1:8000/docs. The `Dockerfile` packages the API alone.

**Schedule:** on Windows, run `scripts\run_daily.bat` from Task Scheduler. In WSL2, link
`dags/electricity_demand.py` into your Airflow `dags` folder and set `PROJECT_DIR`.
`airflow standalone` is for learning, not production.

**Experiment tracking:** `pip install -e ".[tracking]"` makes every `train` record itself in MLflow.

## Design decisions

- **The newest demand used is two days old.** A day's report is published only after the day
  ends. Using yesterday's demand would look great in tests and be impossible in real use.
- **Weather is the forecast made 48 hours earlier**, not the measured weather, for the same reason.
- **DuckDB, not PostgreSQL.** One user, one daily batch and a few hundred thousand rows need no
  server. Many users writing at once would change that.
- **The model predicts a ratio, not megawatts.** Trees cannot predict above the values they were
  trained on, and demand grows.
- **A baseline is always ready.** A model goes live only if it beats every baseline on the last
  four weeks, and `rollback` restores the previous one. The baseline also takes over when recent
  demand is missing.

## Data quality

Bad hours are kept, labelled and left out of calculations. The history contains 27 "frozen"
hours, where a value repeats exactly (mostly 8 to 10 January 2025), and 2 spikes, such as 97,065 MW
between hours above 200,000 MW on 4 April 2025. In
the Grid-India reports from 25 June 2025 to 25 December 2026, 296 hours are missing and 3 are
incomplete. See the `quality_daily` table.

## Known limits

- The detailed data is for India as a whole, not for each region.
- Weather history starts on 20 January 2024.
- Five cities stand in for the weather of the whole country.
- For days not collected live, publication is assumed to be 12 hours after the day ended.
  Corrections can be seen only from the day collection starts.
- The history file does not say if an hourly value is an average or a single reading. The
  Grid-India values here are averages of four readings.
- Holidays come from a general list and miss regional ones.
- Downloading uses the search behind the Grid-India website, which is not a documented API.

## Data sources

- Demand history: Kumar, Mukherjee and Kalita (2025), [Mendeley Data](https://doi.org/10.17632/y58jknpgs8.2), CC BY 4.0
- Recent demand: [Grid-India daily PSP reports](https://grid-india.in/en/reports/daily-psp-report). The files are not redistributed here.
- [Weather data by Open-Meteo.com](https://open-meteo.com/), CC BY 4.0
