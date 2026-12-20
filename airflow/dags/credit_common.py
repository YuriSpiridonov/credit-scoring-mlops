"""Общие настройки задач пайплайна кредитного скоринга.

Каждая задача - отдельный под из образа credit-train в пространстве
имен credit-pipeline. Код пайплайна живет в образе, а DAG только
описывает порядок шагов и условия запуска. Так версии кода и модели
задает образ, собранный в CI, а не воркер Airflow.
"""

from datetime import timedelta

from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from kubernetes.client import models as k8s

NAMESPACE = "credit-pipeline"
# Образ и хранилище задаются переменными Airflow. Шаблоны Jinja
# читают их при запуске задачи, а не при каждом разборе файла DAG.
IMAGE = (
    "{{ var.value.get('credit_train_image', "
    "'cr.yandex/REGISTRY_ID/credit-train:latest') }}"
)
STORAGE = (
    "{{ var.value.get('credit_pipeline_storage', "
    "'s3://credit-scoring-production-reports') }}"
)

DEFAULT_ARGS = {
    "owner": "ml-team",
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}


def pipeline_pod(task_id: str, command: str, *extra_args: str, **kwargs):
    """Создать задачу, которая выполняет команду src.pipeline.retrain в поде."""
    return KubernetesPodOperator(
        task_id=task_id,
        name=f"credit-{task_id.replace('_', '-')}",
        namespace=NAMESPACE,
        image=IMAGE,
        arguments=["src.pipeline.retrain", command, *extra_args],
        env_vars={
            "PIPELINE_STORAGE": STORAGE,
            "PUSHGATEWAY_URL": "prometheus-pushgateway.monitoring.svc:9091",
            "ENVIRONMENT": "production",
            # Итог команды становится XCom для следующих шагов DAG.
            "XCOM_PATH": "/airflow/xcom/return.json",
        },
        # Ключи S3, токен GitHub и адрес MLflow из Secret.
        env_from=[
            k8s.V1EnvFromSource(
                secret_ref=k8s.V1SecretEnvSource(name="credit-pipeline-secrets")
            )
        ],
        container_resources=k8s.V1ResourceRequirements(
            requests={"cpu": "2", "memory": "4Gi"},
            limits={"cpu": "4", "memory": "8Gi"},
        ),
        node_selector={"workload": "cpu"},
        annotations={"sidecar.istio.io/inject": "false"},
        do_xcom_push=True,
        get_logs=True,
        on_finish_action="delete_succeeded_pod",
        startup_timeout_seconds=600,
        **kwargs,
    )
