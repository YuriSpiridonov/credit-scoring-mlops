"""Настройки API из переменных окружения.

В Kubernetes значения приходят из ConfigMap и Secret, поэтому один
образ работает в staging и production без пересборки.
"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    model_path: str
    preprocessor_path: str
    model_version: str
    threshold: float
    ort_threads: int
    log_level: str
    redis_url: str
    cache_ttl: int
    max_batch_size: int


def load_settings() -> Settings:
    return Settings(
        model_path=os.getenv("MODEL_PATH", "models/credit_nn.onnx"),
        preprocessor_path=os.getenv("PREPROCESSOR_PATH", "models/preprocessor.joblib"),
        model_version=os.getenv("MODEL_VERSION", "dev"),
        threshold=float(os.getenv("PREDICTION_THRESHOLD", "0.5")),
        # Один поток на под: масштабируемся числом подов, а не потоков.
        ort_threads=int(os.getenv("ORT_THREADS", "1")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        redis_url=os.getenv("REDIS_URL", ""),
        cache_ttl=int(os.getenv("CACHE_TTL_SECONDS", "3600")),
        max_batch_size=int(os.getenv("MAX_BATCH_SIZE", "1000")),
    )
