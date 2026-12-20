"""FastAPI-сервис для оценки вероятности дефолта на ONNX-модели."""

import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

import pandas as pd
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.api import metrics
from src.api.cache import PredictionCache
from src.api.schemas import CreditApplication
from src.api.settings import load_settings
from src.data.validation import FEATURE_COLUMNS
from src.models.inference import OnnxPredictor

settings = load_settings()


class JsonFormatter(logging.Formatter):
    """Логи в JSON: Loki разбирает поля без регулярных выражений."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
            "model_version": settings.model_version,
        }
        entry.update(getattr(record, "extra_fields", {}))
        return json.dumps(entry, ensure_ascii=False)


handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logger = logging.getLogger("credit_api")
logger.handlers = [handler]
logger.setLevel(settings.log_level)
logger.propagate = False

state: dict = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Модель загружается один раз при старте пода. Readiness-проба
    # не пропускает трафик, пока загрузка не закончится.
    state["predictor"] = OnnxPredictor(
        settings.model_path, settings.preprocessor_path, settings.ort_threads
    )
    state["cache"] = PredictionCache(
        settings.redis_url, settings.cache_ttl, settings.model_version
    )
    metrics.MODEL_INFO.labels(settings.model_version).set(1)
    logger.info("Модель загружена: %s", settings.model_path)
    yield
    state.clear()


app = FastAPI(title="Credit scoring API", version="2.0", lifespan=lifespan)


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    """Посчитать метрики и записать лог для каждого запроса."""
    request_id = request.headers.get("x-request-id", str(uuid.uuid4()))
    start = time.perf_counter()
    response = await call_next(request)
    duration = time.perf_counter() - start
    # Шаблон пути вместо фактического пути, чтобы не плодить метки.
    route = request.scope.get("route")
    path = getattr(route, "path", "unknown")
    metrics.HTTP_REQUESTS.labels(request.method, path, response.status_code).inc()
    metrics.HTTP_LATENCY.labels(request.method, path).observe(duration)
    response.headers["x-request-id"] = request_id
    response.headers["x-model-version"] = settings.model_version
    if path not in ("/metrics", "/health", "/ready"):
        logger.info(
            "Запрос обработан",
            extra={
                "extra_fields": {
                    "request_id": request_id,
                    "method": request.method,
                    "path": path,
                    "status": response.status_code,
                    "duration_ms": round(duration * 1000, 2),
                }
            },
        )
    return response


def score(applications: list[CreditApplication]) -> list[dict]:
    """Посчитать вероятности для проверенных заявок и обновить метрики."""
    # Порядок столбцов важен: препроцессор sklearn проверяет его.
    data = pd.DataFrame(
        [application.model_dump() for application in applications],
        columns=FEATURE_COLUMNS,
    )
    data["ID"] = data["ID"].fillna(0)
    start = time.perf_counter()
    probabilities = state["predictor"].predict_proba(data)
    metrics.INFERENCE_LATENCY.labels(settings.model_version).observe(
        time.perf_counter() - start
    )

    results = []
    for probability in probabilities:
        prediction = int(probability >= settings.threshold)
        metrics.PREDICTIONS.labels(settings.model_version, prediction).inc()
        metrics.PROBABILITY.labels(settings.model_version).observe(probability)
        results.append(
            {
                "prediction": prediction,
                "probability": round(float(probability), 6),
                "model_version": settings.model_version,
            }
        )
    return results


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    """Посчитать ошибки проверки входа, потом вернуть стандартный ответ 422."""
    metrics.VALIDATION_ERRORS.inc()
    return await request_validation_exception_handler(request, error)


@app.post("/predict")
def predict(payload: CreditApplication) -> dict:
    """Вернуть класс и вероятность дефолта для одной заявки."""
    key_data = payload.model_dump()
    cached = state["cache"].get(key_data)
    if cached is not None:
        metrics.CACHE_HITS.inc()
        return cached
    metrics.CACHE_MISSES.inc()
    result = score([payload])[0]
    state["cache"].set(key_data, result)
    return result


@app.post("/predict/batch")
def predict_batch(payload: list[CreditApplication]) -> list[dict]:
    """Вернуть оценки для пакета заявок."""
    if not payload:
        raise HTTPException(status_code=422, detail="Пустой пакет")
    if len(payload) > settings.max_batch_size:
        raise HTTPException(
            status_code=413,
            detail=f"Размер пакета больше {settings.max_batch_size}",
        )
    return score(payload)


@app.get("/health")
def health() -> dict:
    """Liveness-проба: процесс жив и отвечает."""
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict:
    """Readiness-проба: модель загружена и готова к запросам."""
    if "predictor" not in state:
        raise HTTPException(status_code=503, detail="Модель не загружена")
    return {"status": "ready", "model_version": settings.model_version}


@app.get("/model-info")
def model_info() -> dict:
    return {
        "model_version": settings.model_version,
        "model_path": settings.model_path,
        "threshold": settings.threshold,
    }


@app.get("/metrics")
def prometheus_metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
