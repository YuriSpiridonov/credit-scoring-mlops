"""Переобучение модели, автоматическое тестирование и публикация.

Запуски:
  - по расписанию раз в неделю (понедельник, 03:00 UTC);
  - из DAG credit_drift_monitoring при дрифте;
  - из DAG credit_new_data при накоплении новых данных;
  - вручную из интерфейса Airflow.

Кандидат публикуется, только если прошел все проверки из
src/pipeline/checks.py. Публикация создает pull request с новым
dvc.lock, а выкатку делает CI/CD после ревью.
"""

from datetime import datetime, timedelta

from airflow.sdk import DAG, task
from credit_common import DEFAULT_ARGS, pipeline_pod

with DAG(
    dag_id="credit_retraining",
    description="Переобучение и champion/challenger-тестирование модели",
    schedule="0 3 * * 1",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    # Два обучения сразу конкурировали бы за dvc.lock и хранилище.
    max_active_runs=1,
    dagrun_timeout=timedelta(hours=2),
    default_args=DEFAULT_ARGS,
    tags=["credit-scoring", "training"],
) as dag:
    train = pipeline_pod("train", "train", "--run-id", "{{ ts_nodash }}")

    @task.short_circuit
    def candidate_accepted(result: dict) -> bool:
        """Остановить DAG, если кандидат не прошел проверки."""
        for check in result.get("checks", []):
            status = "OK" if check["passed"] else "FAIL"
            print(f"{status} {check['name']}: {check['value']} ({check['rule']})")
        if not result.get("accepted"):
            print("Кандидат отклонен, модель в продакшене не меняется")
        return bool(result.get("accepted"))

    publish = pipeline_pod("publish", "publish", "--run-id", "{{ ts_nodash }}")

    @task
    def report(result: dict) -> None:
        print(
            f"Кандидат {result['run_id']} опубликован. MLflow: "
            f"{result.get('mlflow_version')}, pull request: "
            f"{result.get('pull_request_requested')}"
        )

    candidate_accepted(train.output) >> publish
    report(publish.output)
