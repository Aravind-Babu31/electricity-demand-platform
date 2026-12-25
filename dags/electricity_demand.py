"""Airflow schedule. Each task runs one command of the demand_platform package.

Airflow has its own environment, because its pinned packages can clash with ours.
PROJECT_DIR points at the project folder, which holds the project's own .venv.
"""

import os
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

PROJECT = os.environ.get("PROJECT_DIR", os.path.expanduser("~/electricity-demand-platform"))


def step(command: str, **options) -> BashOperator:
    return BashOperator(
        task_id=command.replace("-", "_"),
        bash_command=f"cd '{PROJECT}' && .venv/bin/python -m demand_platform {command}",
        **options,
    )


with DAG(
    dag_id="electricity_demand",
    description="Fetch demand and weather, build tables, score, and forecast tomorrow",
    schedule="30 7 * * *",  # 7:30 UTC is 13:00 IST, when most reports are published
    start_date=datetime(2026, 12, 1),
    catchup=False,  # the fetch steps look for missed days by themselves
    max_active_runs=1,  # DuckDB allows one writer at a time
    default_args={"retries": 2, "retry_delay": timedelta(minutes=15)},
):
    # "all_done" means: build even if a download failed, using the data we have.
    build = step("build", trigger_rule="all_done")
    [step("update-reports"), step("update-weather")] >> build
    build >> step("score") >> step("train-if-due") >> step("forecast")
