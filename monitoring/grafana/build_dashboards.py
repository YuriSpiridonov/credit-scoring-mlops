"""Генерация JSON-дашбордов Grafana из короткого описания панелей.

Писать JSON дашборда вручную долго, и в нем легко ошибиться. Здесь
каждая панель задается одной строкой: заголовок, тип, запрос. Скрипт
раскладывает панели по сетке и сохраняет файлы в k8s/monitoring/dashboards/.

Запуск: python monitoring/grafana/build_dashboards.py
"""

import json
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[2] / "k8s" / "monitoring" / "dashboards"
PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}

# Фильтр по пространству имен приложения, значение выбирается в шапке.
NS = 'namespace=~"$namespace"'
API = f'{NS},job=~".*credit-api.*"'
HPA = f'{NS},horizontalpodautoscaler="credit-api"'
DEPLOY = f'{NS},deployment=~"credit-api.*"'


def panel(title, kind, targets, unit="short", width=12, height=8, **extra):
    datasource = LOKI if kind == "logs" or extra.pop("loki", False) else PROM
    result = {
        "title": title,
        "type": kind,
        "datasource": datasource,
        "gridPos": {"w": width, "h": height},
        "targets": [
            {"refId": chr(65 + i), "expr": expr, "legendFormat": legend}
            for i, (expr, legend) in enumerate(targets)
        ],
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "options": {},
    }
    result.update(extra)
    return result


def row(title):
    return {"title": title, "type": "row", "gridPos": {"w": 24, "h": 1}}


def layout(panels):
    """Разложить панели слева направо, переходя на новую строку."""
    x = y = line_height = 0
    for index, item in enumerate(panels, start=1):
        grid = item["gridPos"]
        if x + grid["w"] > 24 or item["type"] == "row":
            x, y = 0, y + line_height
            line_height = 0
        grid.update({"x": x, "y": y})
        item["id"] = index
        x += grid["w"]
        line_height = max(line_height, grid["h"])
    return panels


def dashboard(uid, title, panels, tags):
    return {
        "uid": uid,
        "title": title,
        "tags": ["credit-scoring", *tags],
        "timezone": "browser",
        "schemaVersion": 39,
        "refresh": "30s",
        "time": {"from": "now-6h", "to": "now"},
        "templating": {
            "list": [
                {
                    "name": "namespace",
                    "type": "query",
                    "datasource": PROM,
                    "query": "label_values(model_info, namespace)",
                    "includeAll": True,
                    "multi": True,
                    "current": {"text": "All", "value": "$__all"},
                }
            ]
        },
        "panels": layout(panels),
    }


def api_dashboard():
    rate_5xx = (
        f'sum(rate(http_requests_total{{{API},status=~"5.."}}[5m]))'
        f" / sum(rate(http_requests_total{{{API}}}[5m]))"
    )
    return dashboard(
        "credit-api",
        "Credit API: сервис",
        [
            row("Трафик и ошибки"),
            panel(
                "Запросы в секунду по статусу",
                "timeseries",
                [
                    (
                        f"sum by (status) (rate(http_requests_total{{{API}}}[5m]))",
                        "{{status}}",
                    )
                ],
                unit="reqps",
            ),
            panel(
                "Доля ошибок 5xx",
                "stat",
                [(rate_5xx, "5xx")],
                unit="percentunit",
                width=6,
            ),
            panel(
                "Ошибки проверки входа (422) в минуту",
                "stat",
                [
                    (
                        f"sum(rate(model_validation_errors_total{{{API}}}[5m])) * 60",
                        "422",
                    )
                ],
                width=6,
            ),
            row("Задержка"),
            panel(
                "Задержка /predict: p50, p95, p99",
                "timeseries",
                [
                    (
                        f"histogram_quantile({q}, sum by (le) (rate("
                        f'http_request_duration_seconds_bucket{{{API},path="/predict"}}[5m])))',
                        f"p{int(q * 100)}",
                    )
                    for q in (0.5, 0.95, 0.99)
                ],
                unit="s",
            ),
            panel(
                "Время инференса модели, p95",
                "timeseries",
                [
                    (
                        "histogram_quantile(0.95, sum by (le, track) (rate("
                        f"model_inference_duration_seconds_bucket{{{API}}}[5m])))",
                        "{{track}}",
                    )
                ],
                unit="s",
            ),
            row("Ресурсы и масштабирование"),
            panel(
                "CPU по подам",
                "timeseries",
                [
                    (
                        f'sum by (pod) (rate(container_cpu_usage_seconds_total{{{NS},container="api"}}[5m]))',
                        "{{pod}}",
                    )
                ],
                width=8,
            ),
            panel(
                "Память по подам",
                "timeseries",
                [
                    (
                        f'sum by (pod) (container_memory_working_set_bytes{{{NS},container="api"}})',
                        "{{pod}}",
                    )
                ],
                unit="bytes",
                width=8,
            ),
            panel(
                "Реплики: HPA и готовые поды",
                "timeseries",
                [
                    (
                        f"kube_horizontalpodautoscaler_status_current_replicas{{{HPA}}}",
                        "текущие",
                    ),
                    (
                        f"kube_horizontalpodautoscaler_spec_max_replicas{{{HPA}}}",
                        "максимум",
                    ),
                    (
                        f"kube_deployment_status_replicas_ready{{{DEPLOY}}}",
                        "готовы: {{deployment}}",
                    ),
                ],
                width=8,
            ),
            panel(
                "Перезапуски контейнеров за час",
                "stat",
                [
                    (
                        f'sum(increase(kube_pod_container_status_restarts_total{{{NS},container="api"}}[1h]))',
                        "рестарты",
                    )
                ],
                width=8,
            ),
            panel(
                "Доля попаданий в кэш Redis",
                "stat",
                [
                    (
                        f"sum(rate(prediction_cache_hits_total{{{API}}}[15m])) / "
                        f"(sum(rate(prediction_cache_hits_total{{{API}}}[15m])) + "
                        f"sum(rate(prediction_cache_misses_total{{{API}}}[15m])))",
                        "hit rate",
                    )
                ],
                unit="percentunit",
                width=8,
            ),
            panel(
                "Узлы кластера: загрузка CPU",
                "timeseries",
                [
                    (
                        '1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))',
                        "{{instance}}",
                    )
                ],
                unit="percentunit",
                width=8,
            ),
        ],
        ["api"],
    )


def model_dashboard():
    drift = 'job="credit-drift"'
    return dashboard(
        "credit-model",
        "Credit API: модель и дрифт",
        [
            row("Предсказания онлайн"),
            panel(
                "Доля прогнозов дефолта по версиям (A/B)",
                "timeseries",
                [
                    (
                        "sum by (track, model_version) (rate(model_predictions_total"
                        f'{{{API},prediction="1"}}[15m])) / sum by (track, model_version) '
                        f"(rate(model_predictions_total{{{API}}}[15m]))",
                        "{{track}} {{model_version}}",
                    )
                ],
                unit="percentunit",
            ),
            panel(
                "Средняя вероятность дефолта по версиям",
                "timeseries",
                [
                    (
                        "sum by (track) (rate(model_prediction_probability_sum"
                        f"{{{API}}}[15m])) / sum by (track) (rate("
                        f"model_prediction_probability_count{{{API}}}[15m]))",
                        "{{track}}",
                    )
                ],
                unit="percentunit",
            ),
            panel(
                "Распределение вероятности дефолта",
                "heatmap",
                [
                    (
                        "sum by (le) (increase(model_prediction_probability_bucket"
                        f"{{{API}}}[$__rate_interval]))",
                        "{{le}}",
                    )
                ],
                width=24,
            ),
            row("Дрифт данных (Evidently, пакетная проверка)"),
            panel(
                "Дрифт набора данных",
                "stat",
                [(f"credit_drift_dataset_drift{{{drift}}}", "дрифт")],
                width=6,
                description="1 - Evidently нашел дрифт в наборе, 0 - нет",
            ),
            panel(
                "Доля признаков с дрифтом",
                "stat",
                [(f"credit_drift_share_drifted_columns{{{drift}}}", "доля")],
                unit="percentunit",
                width=6,
            ),
            panel(
                "PSI прогнозов",
                "stat",
                [(f"credit_drift_prediction_psi{{{drift}}}", "PSI")],
                width=6,
            ),
            panel(
                "Время последней проверки",
                "stat",
                [
                    (
                        f"time() - credit_drift_last_run_timestamp_seconds{{{drift}}}",
                        "назад",
                    )
                ],
                unit="s",
                width=6,
            ),
            panel(
                "Оценка дрифта по признакам",
                "bargauge",
                [(f"topk(10, credit_drift_feature_score{{{drift}}})", "{{feature}}")],
                width=12,
                height=10,
            ),
            panel(
                "Качество модели на размеченных данных (concept drift)",
                "timeseries",
                [
                    (f"credit_model_roc_auc{{{drift}}}", "ROC-AUC"),
                    (f"credit_model_f1{{{drift}}}", "F1"),
                    (
                        f"credit_model_reference_roc_auc{{{drift}}}",
                        "ROC-AUC при обучении",
                    ),
                ],
                width=12,
                height=10,
            ),
        ],
        ["model", "drift"],
    )


def logs_dashboard():
    selector = '{namespace=~"$namespace", app="credit-api"}'
    return dashboard(
        "credit-logs",
        "Credit API: логи",
        [
            panel(
                "Объем логов по уровню",
                "timeseries",
                [(f"sum by (level) (count_over_time({selector}[1m]))", "{{level}}")],
                width=24,
                loki=True,
            ),
            panel(
                "Медленные запросы (больше 200 мс) в минуту",
                "timeseries",
                [
                    (
                        f"sum(count_over_time({selector} | json | duration_ms > 200 [1m]))",
                        "медленные",
                    )
                ],
                width=12,
                loki=True,
            ),
            panel(
                "Ответы 5xx по логам в минуту",
                "timeseries",
                [
                    (
                        f"sum(count_over_time({selector} | json | status >= 500 [1m]))",
                        "5xx",
                    )
                ],
                width=12,
                loki=True,
            ),
            panel(
                "Ошибки и предупреждения",
                "logs",
                [(f'{selector} | json | level=~"error|warning"', "")],
                width=24,
                height=12,
            ),
        ],
        ["logs"],
    )


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for build in (api_dashboard, model_dashboard, logs_dashboard):
        data = build()
        path = OUTPUT / f"{data['uid']}.json"
        path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"Сохранен дашборд {path}")
