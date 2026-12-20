"""Нагрузочный тест HTTP API: RPS и задержки при разной конкурентности.

Скрипт посылает реальные записи из набора данных параллельными
потоками и записывает p50, p95, p99, RPS и долю ошибок для каждого
уровня конкурентности. Результат нужен для выбора числа подов и
лимитов CPU в Kubernetes.
"""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from src.data.validation import TARGET, load_and_validate


def worker(base_url: str, rows: list[dict], finish: float) -> tuple[list, int]:
    """Отправлять запросы до момента finish, вернуть задержки и ошибки."""
    timings, errors, index = [], 0, 0
    with httpx.Client(base_url=base_url, timeout=10) as client:
        while time.perf_counter() < finish:
            start = time.perf_counter()
            try:
                response = client.post("/predict", json=rows[index % len(rows)])
                if response.status_code != 200:
                    errors += 1
            except httpx.HTTPError:
                errors += 1
            timings.append(time.perf_counter() - start)
            index += 1
    return timings, errors


def run_level(base_url: str, rows: list[dict], concurrency: int, duration: float):
    finish = time.perf_counter() + duration
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        # Каждый поток начинает со своего места в наборе, чтобы
        # запросы не совпадали и кэш не искажал результат.
        futures = [
            pool.submit(worker, base_url, rows[i * 50 :] + rows[: i * 50], finish)
            for i in range(concurrency)
        ]
        results = [future.result() for future in futures]
    timings = np.concatenate([np.array(t) for t, _ in results]) * 1000
    errors = sum(e for _, e in results)
    return {
        "concurrency": concurrency,
        "requests": int(len(timings)),
        "rps": round(len(timings) / duration, 1),
        "p50_ms": round(float(np.percentile(timings, 50)), 2),
        "p95_ms": round(float(np.percentile(timings, 95)), 2),
        "p99_ms": round(float(np.percentile(timings, 99)), 2),
        "error_rate": round(errors / max(len(timings), 1), 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Нагрузочный тест API.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--input", default="UCI_Credit_Card.csv")
    parser.add_argument("--concurrency", default="1,2,4,8,16")
    parser.add_argument("--duration", type=float, default=15)
    parser.add_argument("--name", default="api-local")
    parser.add_argument("--output-dir", default="reports/benchmark")
    args = parser.parse_args()

    data = load_and_validate(args.input).drop(columns=[TARGET]).head(2000)
    rows = json.loads(data.to_json(orient="records"))
    results = []
    for level in [int(value) for value in args.concurrency.split(",")]:
        results.append(run_level(args.base_url, rows, level, args.duration))
        print(results[-1])

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / f"{args.name}.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
    table = pd.DataFrame(results).to_markdown(index=False)
    (output_dir / f"{args.name}.md").write_text(
        f"# Нагрузочный тест API: {args.name}\n\n{table}\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
