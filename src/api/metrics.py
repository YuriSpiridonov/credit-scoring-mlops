"""Метрики Prometheus для API модели."""

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Число HTTP-запросов",
    ["method", "path", "status"],
)

HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Время обработки HTTP-запроса",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)

PREDICTIONS = Counter(
    "model_predictions_total",
    "Число предсказаний по классам",
    ["model_version", "prediction"],
)

PROBABILITY = Histogram(
    "model_prediction_probability",
    "Распределение вероятности дефолта",
    ["model_version"],
    buckets=tuple(i / 10 for i in range(1, 11)),
)

INFERENCE_LATENCY = Histogram(
    "model_inference_duration_seconds",
    "Время инференса без сетевых накладных расходов",
    ["model_version"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25),
)

VALIDATION_ERRORS = Counter(
    "model_validation_errors_total",
    "Число запросов, не прошедших проверку входных данных",
)

CACHE_HITS = Counter("prediction_cache_hits_total", "Попадания в кэш Redis")
CACHE_MISSES = Counter("prediction_cache_misses_total", "Промахи кэша Redis")

MODEL_INFO = Gauge(
    "model_info",
    "Загруженная версия модели (значение всегда 1)",
    ["model_version"],
)
