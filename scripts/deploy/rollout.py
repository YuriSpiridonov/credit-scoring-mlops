"""Управление выкаткой новой версии API через Istio.

Стратегии используют два Deployment: credit-api (stable) и
credit-api-canary (canary). Скрипт меняет образ canary, веса в
VirtualService и проверяет метрики в Prometheus на каждом шаге.

Команды:
  canary    - постепенный перевод трафика 10 -> 25 -> 50%, затем promote;
  bluegreen - canary поднимается в полном размере, трафик переключается сразу;
  shadow    - копия трафика идет в canary, ответы canary отбрасываются;
  ab        - фиксированное деление трафика для A/B-теста моделей;
  promote   - перевести stable на новый образ и убрать canary;
  rollback  - вернуть весь трафик в stable и убрать canary;
  monitor   - следить за stable после выкатки и откатить при проблемах.

При провале проверки canary и bluegreen сами вызывают rollback
и завершаются с кодом 1, поэтому шаг CI тоже падает.
"""

import argparse
import json
import math
import subprocess
import sys
import time
from dataclasses import dataclass

import requests

STABLE = "credit-api"
CANARY = "credit-api-canary"


@dataclass
class Thresholds:
    max_error_rate: float = 0.01
    max_p95_seconds: float = 0.3
    # Canary может быть медленнее stable не больше чем в 1.5 раза.
    max_latency_ratio: float = 1.5
    min_requests: int = 20


@dataclass
class TrackMetrics:
    requests: float
    error_rate: float
    p95_seconds: float


def log(message: str) -> None:
    print(f"[rollout] {message}", flush=True)


def kubectl(namespace: str, *args: str) -> str:
    command = ["kubectl", "-n", namespace, *args]
    log(" ".join(command))
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return result.stdout


# ---------- Решение по метрикам (чистые функции, покрыты тестами) ----------


def evaluate(
    candidate: TrackMetrics,
    baseline: TrackMetrics | None,
    thresholds: Thresholds,
) -> tuple[bool, list[str]]:
    """Решить, здорова ли версия. Вернуть результат и список причин."""
    problems = []
    if candidate.requests < thresholds.min_requests:
        # Мало запросов: статистики нет, но и повода для отката тоже.
        return True, [f"мало запросов ({candidate.requests:.0f}), проверка пропущена"]
    if candidate.error_rate > thresholds.max_error_rate:
        problems.append(
            f"доля ошибок {candidate.error_rate:.2%} > {thresholds.max_error_rate:.2%}"
        )
    if candidate.p95_seconds > thresholds.max_p95_seconds:
        problems.append(
            f"p95 {candidate.p95_seconds * 1000:.0f} мс > "
            f"{thresholds.max_p95_seconds * 1000:.0f} мс"
        )
    if (
        baseline is not None
        and baseline.requests >= thresholds.min_requests
        and baseline.p95_seconds > 0
        and candidate.p95_seconds > baseline.p95_seconds * thresholds.max_latency_ratio
    ):
        problems.append(
            f"p95 canary в {candidate.p95_seconds / baseline.p95_seconds:.1f} раза "
            "выше, чем у stable"
        )
    return not problems, problems


def virtual_service_routes(
    stable_weight: int, canary_weight: int, mirror_percent: int = 0
) -> list[dict]:
    """Собрать список http-маршрутов VirtualService."""
    main = {
        "name": "main",
        "route": [
            {
                "destination": {"host": "credit-api", "subset": "stable"},
                "weight": stable_weight,
            },
            {
                "destination": {"host": "credit-api", "subset": "canary"},
                "weight": canary_weight,
            },
        ],
        "timeout": "5s",
        "retries": {
            "attempts": 2,
            "perTryTimeout": "2s",
            "retryOn": "5xx,reset,connect-failure",
        },
    }
    if mirror_percent:
        main["mirror"] = {"host": "credit-api", "subset": "canary"}
        main["mirrorPercentage"] = {"value": float(mirror_percent)}
    pinned = {
        "name": "pinned-canary",
        "match": [{"headers": {"x-model-track": {"exact": "canary"}}}],
        "route": [{"destination": {"host": "credit-api", "subset": "canary"}}],
    }
    return [pinned, main]


# ---------- Работа с кластером и Prometheus ----------


class Prometheus:
    def __init__(self, url: str, namespace: str, window: str = "2m"):
        self.url = url.rstrip("/")
        self.namespace = namespace
        self.window = window

    def query(self, promql: str) -> float:
        response = requests.get(
            f"{self.url}/api/v1/query", params={"query": promql}, timeout=10
        )
        response.raise_for_status()
        result = response.json()["data"]["result"]
        if not result:
            return 0.0
        value = float(result[0]["value"][1])
        return 0.0 if math.isnan(value) else value

    def track(self, track: str) -> TrackMetrics:
        selector = f'namespace="{self.namespace}",track="{track}",path=~"/predict.*"'
        w = self.window
        requests_count = self.query(
            f"sum(increase(http_requests_total{{{selector}}}[{w}]))"
        )
        errors = self.query(
            f'sum(increase(http_requests_total{{{selector},status=~"5.."}}[{w}]))'
        )
        p95 = self.query(
            "histogram_quantile(0.95, sum by (le) ("
            f"rate(http_request_duration_seconds_bucket{{{selector}}}[{w}])))"
        )
        error_rate = errors / requests_count if requests_count else 0.0
        return TrackMetrics(requests_count, error_rate, p95)

    def positive_share(self, track: str) -> float:
        """Доля предсказаний класса 1 (дефолт) у версии за окно."""
        version_selector = f'namespace="{self.namespace}",track="{track}"'
        w = self.window
        positive = self.query(
            "sum(increase(model_predictions_total"
            f'{{{version_selector},prediction="1"}}[{w}]))'
        )
        total = self.query(
            f"sum(increase(model_predictions_total{{{version_selector}}}[{w}]))"
        )
        return positive / total if total else 0.0


def set_routes(namespace: str, stable: int, canary: int, mirror: int = 0) -> None:
    patch = {"spec": {"http": virtual_service_routes(stable, canary, mirror)}}
    kubectl(
        namespace,
        "patch",
        "virtualservice",
        "credit-api",
        "--type",
        "merge",
        "-p",
        json.dumps(patch),
    )


def start_canary(namespace: str, image: str, version: str, replicas: int) -> None:
    """Задать canary новый образ и метку версии, дождаться готовности."""
    patch = {
        "spec": {
            "replicas": replicas,
            "template": {
                "metadata": {"labels": {"version": version}},
                "spec": {"containers": [{"name": "api", "image": image}]},
            },
        }
    }
    kubectl(namespace, "patch", "deployment", CANARY, "-p", json.dumps(patch))
    kubectl(namespace, "rollout", "status", f"deployment/{CANARY}", "--timeout=300s")


def stable_replicas(namespace: str) -> int:
    output = kubectl(
        namespace, "get", "deployment", STABLE, "-o", "jsonpath={.spec.replicas}"
    )
    return int(output or 1)


def rollback(namespace: str) -> None:
    log("Откат: весь трафик в stable, canary масштабируется в 0")
    set_routes(namespace, 100, 0)
    kubectl(namespace, "scale", "deployment", CANARY, "--replicas=0")


def promote(namespace: str, image: str, version: str) -> None:
    """Обновить stable, потом вернуть ему трафик и убрать canary.

    Пока stable обновляется, трафик обслуживает canary с той же версией.
    """
    patch = {
        "spec": {
            "template": {
                "metadata": {"labels": {"version": version}},
                "spec": {"containers": [{"name": "api", "image": image}]},
            }
        }
    }
    kubectl(namespace, "patch", "deployment", STABLE, "-p", json.dumps(patch))
    kubectl(namespace, "rollout", "status", f"deployment/{STABLE}", "--timeout=600s")
    set_routes(namespace, 100, 0)
    kubectl(namespace, "scale", "deployment", CANARY, "--replicas=0")
    log(f"Версия {version} переведена в stable")


def check_step(prometheus: Prometheus, thresholds: Thresholds) -> bool:
    canary = prometheus.track("canary")
    stable = prometheus.track("stable")
    healthy, reasons = evaluate(canary, stable, thresholds)
    log(
        f"canary: запросов {canary.requests:.0f}, ошибки {canary.error_rate:.2%}, "
        f"p95 {canary.p95_seconds * 1000:.0f} мс; stable p95 "
        f"{stable.p95_seconds * 1000:.0f} мс"
    )
    for reason in reasons:
        log(f"  {reason}")
    return healthy


# ---------- Стратегии ----------


def run_canary(args, prometheus, thresholds) -> int:
    start_canary(args.namespace, args.image, args.version, args.canary_replicas)
    for weight in args.steps:
        set_routes(args.namespace, 100 - weight, weight)
        log(f"Canary получает {weight}% трафика, ожидание {args.step_seconds} с")
        time.sleep(args.step_seconds)
        if not check_step(prometheus, thresholds):
            rollback(args.namespace)
            return 1
    promote(args.namespace, args.image, args.version)
    return 0


def run_bluegreen(args, prometheus, thresholds) -> int:
    # "Green" поднимается в том же размере, что и текущий "blue".
    start_canary(
        args.namespace, args.image, args.version, stable_replicas(args.namespace)
    )
    if args.smoke_url:
        smoke = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.deploy.smoke_test",
                "--base-url",
                args.smoke_url,
                "--header",
                "x-model-track=canary",
            ]
        )
        if smoke.returncode != 0:
            rollback(args.namespace)
            return 1
    set_routes(args.namespace, 0, 100)
    log(f"Трафик переключен на новую версию, наблюдение {args.step_seconds} с")
    time.sleep(args.step_seconds)
    if not check_step(prometheus, thresholds):
        # Старая версия еще работает, поэтому откат мгновенный.
        rollback(args.namespace)
        return 1
    promote(args.namespace, args.image, args.version)
    return 0


def run_shadow(args, prometheus, thresholds) -> int:
    start_canary(args.namespace, args.image, args.version, args.canary_replicas)
    set_routes(args.namespace, 100, 0, mirror=100)
    log(f"Shadow-режим: копия трафика идет в canary {args.step_seconds} с")
    time.sleep(args.step_seconds)
    healthy = check_step(prometheus, thresholds)
    log(
        "Доля прогнозов дефолта: stable "
        f"{prometheus.positive_share('stable'):.2%}, canary "
        f"{prometheus.positive_share('canary'):.2%}"
    )
    rollback(args.namespace)
    return 0 if healthy else 1


def run_ab(args, prometheus, thresholds) -> int:
    start_canary(args.namespace, args.image, args.version, args.canary_replicas)
    set_routes(args.namespace, 100 - args.ab_percent, args.ab_percent)
    log(
        f"A/B-тест запущен: {args.ab_percent}% трафика у версии {args.version}. "
        "Итоги смотрите на дашборде 'Credit API: A/B'. Завершение теста: "
        "команда promote или rollback."
    )
    return 0


def run_monitor(args, prometheus, thresholds) -> int:
    finish = time.time() + args.step_seconds
    while time.time() < finish:
        time.sleep(30)
        stable = prometheus.track("stable")
        healthy, reasons = evaluate(stable, None, thresholds)
        log(
            f"stable: ошибки {stable.error_rate:.2%}, "
            f"p95 {stable.p95_seconds * 1000:.0f} мс"
        )
        if not healthy:
            for reason in reasons:
                log(f"  {reason}")
            log("Проблемы после выкатки, откат Deployment на прошлую ревизию")
            kubectl(args.namespace, "rollout", "undo", f"deployment/{STABLE}")
            kubectl(
                args.namespace,
                "rollout",
                "status",
                f"deployment/{STABLE}",
                "--timeout=600s",
            )
            return 1
    log("Наблюдение завершено, проблем нет")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Выкатка API через Istio.")
    parser.add_argument(
        "command",
        choices=[
            "canary",
            "bluegreen",
            "shadow",
            "ab",
            "promote",
            "rollback",
            "monitor",
        ],
    )
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--image", default="")
    parser.add_argument("--version", default="")
    parser.add_argument("--prometheus-url", default="http://127.0.0.1:9090")
    parser.add_argument("--steps", default="10,25,50")
    parser.add_argument("--step-seconds", type=int, default=180)
    parser.add_argument("--canary-replicas", type=int, default=1)
    parser.add_argument("--ab-percent", type=int, default=50)
    parser.add_argument("--smoke-url", default="")
    parser.add_argument("--max-error-rate", type=float, default=0.01)
    parser.add_argument("--max-p95-ms", type=float, default=300)
    args = parser.parse_args()
    args.steps = [int(value) for value in args.steps.split(",")]

    if args.command in ("canary", "bluegreen", "shadow", "ab", "promote"):
        if not args.image or not args.version:
            parser.error("для этой команды нужны --image и --version")

    thresholds = Thresholds(
        max_error_rate=args.max_error_rate, max_p95_seconds=args.max_p95_ms / 1000
    )
    prometheus = Prometheus(args.prometheus_url, args.namespace)
    if args.command == "rollback":
        rollback(args.namespace)
        return 0
    if args.command == "promote":
        promote(args.namespace, args.image, args.version)
        return 0
    commands = {
        "canary": run_canary,
        "bluegreen": run_bluegreen,
        "shadow": run_shadow,
        "ab": run_ab,
        "monitor": run_monitor,
    }
    return commands[args.command](args, prometheus, thresholds)


if __name__ == "__main__":
    sys.exit(main())
