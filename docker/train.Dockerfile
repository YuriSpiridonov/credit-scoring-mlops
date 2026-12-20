# syntax=docker/dockerfile:1.7
# Образ для задач переобучения и мониторинга дрифта. Airflow запускает
# его через KubernetesPodOperator. Внутри есть DVC: задача сама берет
# нужную версию данных из Object Storage и отправляет туда новую модель.
#
# Сборка из корня репозитория:
#   docker build -f docker/train.Dockerfile -t credit-train .

ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ${PYTHON_IMAGE} AS wheels
WORKDIR /build
COPY requirements-serve.txt requirements-pipeline.txt ./
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements-pipeline.txt

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MLFLOW_DISABLE_AGENT_HINT=1
# git нужен DVC для части команд, даже в режиме без репозитория.
RUN apt-get update \
    && apt-get install --no-install-recommends -y git \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=wheels,source=/wheels,target=/wheels \
    pip install --no-cache-dir --no-index --find-links /wheels /wheels/*.whl \
    && useradd --uid 10001 --create-home --shell /bin/bash pipeline
WORKDIR /workspace
COPY .dvc/config .dvc/config
COPY .dvcignore dvc.yaml dvc.lock params.yaml metrics_nn.json UCI_Credit_Card.csv ./
COPY data/incoming.dvc data/incoming.dvc
COPY src src
# Каталог работает без git-репозитория: версии данных и моделей задает
# dvc.lock, а задачи пайплайна передают его через бакет.
# Пайплайн пишет в рабочий каталог (модели, кэш DVC), поэтому он
# принадлежит пользователю без root-прав.
RUN dvc config --local core.no_scm true \
    && chown -R 10001:10001 /workspace
USER 10001
ENTRYPOINT ["python", "-m"]
CMD ["src.pipeline.retrain", "--help"]
