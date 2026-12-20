# syntax=docker/dockerfile:1.7
# Образ API в несколько стадий:
#   wheels    - сборка колес зависимостей (компиляторы не попадают в итог);
#   model-dvc - загрузка версии модели из DVC-хранилища в Object Storage;
#   model-local - копирование модели из контекста сборки (локальная сборка);
#   runtime   - минимальный образ с колесами, кодом и моделью.
#
# Сборка с моделью из DVC (CI):
#   docker build --secret id=aws_access_key_id,env=AWS_ACCESS_KEY_ID \
#     --secret id=aws_secret_access_key,env=AWS_SECRET_ACCESS_KEY .
# Сборка с локальной моделью из models/:
#   docker build --build-arg MODEL_SOURCE=local .

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG MODEL_SOURCE=dvc

FROM ${PYTHON_IMAGE} AS wheels
WORKDIR /build
COPY requirements-serve.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements-serve.txt

FROM ${PYTHON_IMAGE} AS model-dvc
WORKDIR /repo
RUN pip install --no-cache-dir "dvc[s3]==3.67.1"
COPY .dvc/config .dvc/config
COPY dvc.yaml dvc.lock ./
# Ключи передаются как build secrets: они не остаются в слоях образа
# и не видны в docker history. Хеши файлов берутся из dvc.lock, поэтому
# образ получает ровно ту версию модели, что закоммичена в git.
RUN --mount=type=secret,id=aws_access_key_id \
    --mount=type=secret,id=aws_secret_access_key \
    export AWS_ACCESS_KEY_ID="$(cat /run/secrets/aws_access_key_id)" \
    && export AWS_SECRET_ACCESS_KEY="$(cat /run/secrets/aws_secret_access_key)" \
    && dvc config --local core.no_scm true \
    && dvc pull convert_onnx train_nn \
    && mkdir -p /model \
    && cp models/credit_nn.onnx models/preprocessor.joblib /model/

FROM ${PYTHON_IMAGE} AS model-local
COPY models/credit_nn.onnx models/preprocessor.joblib /model/

# Стадия-псевдоним: выбор источника модели через build-arg.
FROM model-${MODEL_SOURCE} AS model

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MODEL_PATH=/app/models/credit_nn.onnx \
    PREPROCESSOR_PATH=/app/models/preprocessor.joblib
WORKDIR /app
RUN --mount=type=bind,from=wheels,source=/wheels,target=/wheels \
    pip install --no-cache-dir --no-index --find-links /wheels /wheels/*.whl \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --chown=10001 src src
COPY --from=model --chown=10001 /model models
ARG MODEL_VERSION=dev
ENV MODEL_VERSION=${MODEL_VERSION}
LABEL org.opencontainers.image.title="credit-scoring-api" \
      org.opencontainers.image.version="${MODEL_VERSION}"
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
