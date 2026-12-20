"""Проверка, что DAG Airflow импортируются и связаны правильно.

Airflow не работает в Windows, поэтому тест выполняется в CI (Linux),
а локально пропускается.
"""

import importlib
import sys
from pathlib import Path

import pytest

pytest.importorskip("airflow")
pytest.importorskip("airflow.providers.cncf.kubernetes")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "airflow" / "dags"))


def load(name):
    return importlib.import_module(name).dag


def downstream(dag, task_id):
    return dag.get_task(task_id).downstream_task_ids


def test_drift_dag_triggers_retraining():
    dag = load("credit_drift_monitoring")
    assert downstream(dag, "check_drift") == {"drift_requires_retraining"}
    assert downstream(dag, "drift_requires_retraining") == {"trigger_retraining"}
    assert dag.get_task("trigger_retraining").trigger_dag_id == "credit_retraining"


def test_new_data_dag_triggers_retraining():
    dag = load("credit_new_data")
    assert downstream(dag, "enough_new_data") == {"trigger_retraining"}


def test_retraining_dag_publishes_only_after_checks():
    dag = load("credit_retraining")
    assert downstream(dag, "train") == {"candidate_accepted"}
    assert downstream(dag, "candidate_accepted") == {"publish"}
    assert downstream(dag, "publish") == {"report"}
    assert dag.max_active_runs == 1
