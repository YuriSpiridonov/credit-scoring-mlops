"""Ежедневная проверка дрифта и запуск переобучения при дрифте."""

from datetime import datetime

from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.sdk import DAG, task
from credit_common import DEFAULT_ARGS, pipeline_pod

with DAG(
    dag_id="credit_drift_monitoring",
    description="Evidently: дрифт данных, прогнозов и качества модели",
    schedule="0 6 * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    default_args=DEFAULT_ARGS,
    tags=["credit-scoring", "monitoring"],
) as dag:
    check_drift = pipeline_pod("check_drift", "check-drift")

    @task.short_circuit
    def drift_requires_retraining(result: dict) -> bool:
        """Продолжить, только если проверка рекомендует переобучение."""
        print(f"Итог проверки дрифта: {result}")
        return bool(result and result.get("retrain"))

    trigger_retraining = TriggerDagRunOperator(
        task_id="trigger_retraining",
        trigger_dag_id="credit_retraining",
        conf={
            "reason": "drift",
            "drift": "{{ ti.xcom_pull(task_ids='check_drift') }}",
        },
    )

    drift_requires_retraining(check_drift.output) >> trigger_retraining
