# Electricity Demand Platform

Grid operators plan tomorrow's supply today, so they need a forecast of tomorrow's
demand. This project collects the data needed to build and judge such a forecast, and
keeps every version of it.

**Why keep versions?** Published demand figures can be corrected later. A model must be
trained and tested only on values that were known at the time, so old values are never
overwritten.

## Status

In progress. The code for raw collection is written and tested against made-up replies,
but not yet against the live services. It uses a US region (New York ISO) for now.
Indian demand data is being evaluated as a replacement.

Planned: demand history, data quality checks, dbt models, scheduling with Airflow,
baseline forecasts, a forecasting model, and an API.

## How it works

```mermaid
flowchart LR
    EIA[EIA API<br>hourly demand] --> F[Fetch one UTC day]
    OM[Open-Meteo API<br>past weather forecasts] --> F
    F --> C{Same data as the<br>latest version?}
    C -- yes --> N[Save nothing]
    C -- no --> S[Save a new version]
```

| File | What it does |
|---|---|
| `config.py` | Regions, folders, and reading the API key |
| `http.py` | Timeouts, retries, and hiding the key |
| `sources.py` | The two API calls and checks on each reply |
| `storage.py` | Compares with the latest version and saves changes |
| `cli.py` | The `fetch`, `history` and `daily` commands |

## Setup (Windows PowerShell)

You need Python 3.10 or newer and Git.

```powershell
git clone https://github.com/Aravind-Babu31/electricity-demand-platform.git
cd electricity-demand-platform
py -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

Weather needs no key. For demand, get a [free EIA key](https://www.eia.gov/opendata/), then:

```powershell
Copy-Item .env.example .env
notepad .env
```

Put the key after `EIA_API_KEY=` and save. Git ignores `.env`, so the key stays on your
machine.

## Use

```powershell
.venv\Scripts\python -m demand_platform fetch --source weather --date 2026-12-23
.venv\Scripts\python -m demand_platform fetch --source demand --date 2026-12-23
.venv\Scripts\python -m demand_platform history --source demand --date 2026-12-23
.venv\Scripts\python -m demand_platform daily
```

`daily` checks the last 7 complete days again for revisions, and fetches any earlier day
missed since collection began.

To run it every day at 10:00, run this once from the project folder:

```powershell
$action = New-ScheduledTaskAction -Execute "$PWD\scripts\run_daily.bat"
$trigger = New-ScheduledTaskTrigger -Daily -At 10:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Electricity demand daily fetch" -Action $action -Trigger $trigger -Settings $settings
```

If the laptop is off at 10:00, Windows starts the job when it can. Output goes to
`data\daily.log`.

## Known limits

- Revisions are visible only from the day collection starts, and only if they happen
  between two runs. A change after the 7-day recheck window is missed.
- `data/` exists only on the machine that collected it. Back it up, because past versions
  cannot be downloaded again.
- One weather point (New York City) stands in for the whole region.
- Days are UTC days. EIA labels an hour by when it ends, so `T01` covers 00:00 to 01:00.

## Data sources

- [U.S. Energy Information Administration, Hourly Electric Grid Monitor](https://www.eia.gov/electricity/930-content/about.html)
- [Weather data by Open-Meteo.com](https://open-meteo.com/), CC BY 4.0, free for non-commercial use
