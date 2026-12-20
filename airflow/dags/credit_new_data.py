"""Ежечасная проверка новых размеченных данных.

Исходы по кредитам приходят партиями. Когда накопилось достаточно
новых строк, DAG запускает переобучение, не дожидаясь расписания.
"""

from datetime import datetime

from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.sdk import DAG, task
from credit_common import DEFAULT_ARGS, pipeline_pod

with DAG(
    dag_id="credit_new_data",
    description="Триггер переобучения по объему новых размеченных данных",
    schedule="@hourly",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["credit-scoring", "data"],
) as dag:
    count_new_data = pipeline_pod(
        "count_new_data", "count-new-data", "--min-new-rows", "5000"
    )

    @task.short_circuit
    def enough_new_data(result: dict) -> bool:
        print(f"Новых строк: {result.get('new_rows')}")
        return bool(result and result.get("retrain"))

    trigger_retraining = TriggerDagRunOperator(
        task_id="trigger_retraining",
        trigger_dag_id="credit_retraining",
        conf={"reason": "new_data"},
    )

    enough_new_data(count_new_data.output) >> trigger_retraining
