"""Нагрузочный бенчмарк модели на разных конфигурациях CPU и GPU.

Скрипт перебирает версии модели, провайдеры ONNX Runtime (CPU, CUDA),
число потоков и размер батча. Для каждой комбинации он измеряет
задержку (p50, p95, p99) и пропускную способность в строках в секунду.

Число потоков моделирует размер инстанса: 1, 2 и 4 vCPU. На машине
с GPU установите onnxruntime-gpu, тогда скрипт добавит CUDA-провайдер.
"""

import argparse
import json
import os
import platform
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import pandas as pd

from src.data.validation import load_and_validate
from src.models.inference import OnnxPredictor, create_session
from src.models.train import load_params
from src.models.train_nn import split_data

MODELS = {
    "fp32": "models/credit_nn.onnx",
    "int8": "models/credit_nn_int8.onnx",
    "pruned": "models/credit_nn_pruned.onnx",
}


def run_timed(predict, data, duration: float) -> dict:
    """Вызывать predict в течение duration секунд и собрать статистику."""
    for _ in range(20):
        predict(data)
    timings = []
    finish = time.perf_counter() + duration
    while time.perf_counter() < finish:
        start = time.perf_counter()
        predict(data)
        timings.append(time.perf_counter() - start)
    timings_ms = np.array(timings) * 1000
    return {
        "calls": len(timings),
        "p50_ms": round(float(np.percentile(timings_ms, 50)), 4),
        "p95_ms": round(float(np.percentile(timings_ms, 95)), 4),
        "p99_ms": round(float(np.percentile(timings_ms, 99)), 4),
        "rows_per_sec": round(len(data) * len(timings) / sum(timings)),
    }


def available_providers() -> list[str]:
    """Вернуть провайдеры для теста: CPU всегда, CUDA при наличии."""
    providers = ["CPUExecutionProvider"]
    if "CUDAExecutionProvider" in ort.get_available_providers():
        providers.insert(0, "CUDAExecutionProvider")
    return providers


def benchmark_models(matrix, threads_list, batches, duration) -> list[dict]:
    """Замерить только ONNX-граф сети, без препроцессинга."""
    rows = []
    for provider in available_providers():
        for name, path in MODELS.items():
            if not Path(path).exists():
                continue
            # На GPU число потоков CPU почти не влияет, берем одно значение.
            thread_options = threads_list if provider.startswith("CPU") else [1]
            for threads in thread_options:
                session = create_session(path, [provider], threads)

                def predict(x, session=session):
                    return session.run(None, {"features": x})

                for batch in batches:
                    stats = run_timed(predict, matrix[:batch], duration)
                    rows.append(
                        {
                            "stage": "model",
                            "provider": provider.replace("ExecutionProvider", ""),
                            "model": name,
                            "threads": threads,
                            "batch": batch,
                            **stats,
                        }
                    )
                    print(rows[-1])
    return rows


def benchmark_end_to_end(raw: pd.DataFrame, threads_list, batches, duration):
    """Замерить полный путь API: признаки, препроцессинг и сеть."""
    rows = []
    for threads in threads_list:
        predictor = OnnxPredictor(MODELS["fp32"], "models/preprocessor.joblib", threads)
        for batch in batches:
            stats = run_timed(predictor.predict_proba, raw.iloc[:batch], duration)
            rows.append(
                {
                    "stage": "end_to_end",
                    "provider": "CPU",
                    "model": "fp32",
                    "threads": threads,
                    "batch": batch,
                    **stats,
                }
            )
            print(rows[-1])
    return rows


def write_markdown(rows: list[dict], info: dict, path: Path) -> None:
    """Сохранить таблицу результатов в Markdown для отчета."""
    table = pd.DataFrame(rows)
    lines = [
        f"# Результаты бенчмарка: {info['host']}",
        "",
        f"- Процессор: {info['processor']}",
        f"- Логических ядер: {info['cpu_count']}",
        f"- ONNX Runtime: {info['onnxruntime']}",
        f"- Провайдеры: {', '.join(info['providers'])}",
        "",
        table.to_markdown(index=False),
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Бенчмарк инференса модели.")
    parser.add_argument("--input", default="data/processed/credit_card.csv")
    parser.add_argument("--threads", default="1,2,4")
    parser.add_argument("--batches", default="1,32,256,1024")
    parser.add_argument("--duration", type=float, default=1.0)
    parser.add_argument("--host", default=platform.node() or "local")
    parser.add_argument("--output-dir", default="reports/benchmark")
    args = parser.parse_args()

    threads_list = [int(value) for value in args.threads.split(",")]
    batches = [int(value) for value in args.batches.split(",")]
    params = load_params()
    _, _, x_test, _, _, _ = split_data(args.input, params)
    predictor = OnnxPredictor(MODELS["fp32"], "models/preprocessor.joblib")
    matrix = predictor.preprocessor.transform(x_test).astype(np.float32)
    raw = load_and_validate(args.input).drop(columns=["default.payment.next.month"])

    info = {
        "host": args.host,
        "processor": platform.processor() or platform.machine(),
        "cpu_count": os.cpu_count(),
        "onnxruntime": ort.__version__,
        "providers": available_providers(),
    }
    rows = benchmark_models(matrix, threads_list, batches, args.duration)
    rows += benchmark_end_to_end(raw, threads_list, batches, args.duration)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    result = {"info": info, "results": rows}
    (output_dir / f"{args.host}.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    write_markdown(rows, info, output_dir / f"{args.host}.md")
    print(f"Результаты сохранены в {output_dir}")


if __name__ == "__main__":
    main()
