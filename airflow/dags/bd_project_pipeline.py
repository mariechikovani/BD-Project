"""Airflow DAG for the project pipeline.

The tasks and their dependencies come from src/pipeline_graph.py, the same graph the
local runner (src/run_pipeline.py) uses. Each task runs its command from the repository
root with BashOperator. Collection runs daily at 00:30 UTC, after the 00:00 UTC prediction
boundary, so each run adds the previous day's data; catchup is off because the history
for 2023-2025 is built once with the local runner.

Setup (Airflow 2.9+ or 3.x):
    export BD_PROJECT_ROOT=/path/to/BD-Project
    export AIRFLOW__CORE__DAGS_FOLDER=$BD_PROJECT_ROOT/airflow/dags
    airflow standalone
"""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(os.environ.get("BD_PROJECT_ROOT", Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(ROOT / "src"))

from pipeline_graph import order  # noqa: E402

try:
    from airflow import DAG
    try:
        from airflow.providers.standard.operators.bash import BashOperator
    except ImportError:  # Airflow 2
        from airflow.operators.bash import BashOperator
except ImportError:  # Airflow is not installed: the file can still be imported and checked
    DAG = None

PYTHON = os.environ.get("BD_PROJECT_PYTHON", sys.executable)

if DAG is not None:
    with DAG(
        dag_id="bd_project_pipeline",
        start_date=datetime(2026, 1, 1),
        schedule="30 0 * * *",
        catchup=False,
        max_active_runs=1,
        default_args={"retries": 2, "retry_delay": timedelta(minutes=10)},
        tags=["bd-project"],
    ) as dag:
        ops = {}
        for t in order():
            ops[t.name] = BashOperator(
                task_id=t.name,
                bash_command=f"cd '{ROOT}' && " + t.command.replace("python ", f"'{PYTHON}' ", 1),
                pool="gpu" if t.stage == "score" else "default_pool",
            )
        for t in order():
            for n in t.needs:
                ops[n] >> ops[t.name]
