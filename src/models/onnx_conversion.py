"""Конвертация нейронной сети в ONNX и проверка корректности конвертации."""

import argparse
import json
import time
from pathlib import Path

import joblib
import numpy as np
import onnx
import torch

from src.models.inference import create_session
from src.models.nn import ProbabilityWrapper, load_checkpoint
from src.models.train import load_params
from src.models.train_nn import split_data

# Допуск взят с запасом: float32 в PyTorch и ONNX Runtime дает
# расхождения порядка 1e-7, но порядок операций может отличаться.
TOLERANCE = 1e-5


def export_to_onnx(model: torch.nn.Module, input_dim: int, onnx_path: str) -> None:
    """Экспортировать сеть с сигмоидой в ONNX с переменным размером батча."""
    wrapper = ProbabilityWrapper(model).eval()
    dummy = torch.randn(2, input_dim, dtype=torch.float32)
    Path(onnx_path).parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        wrapper,
        (dummy,),
        onnx_path,
        input_names=["features"],
        output_names=["probability"],
        # Новый экспортер на базе torch.export. Размер батча объявлен
        # динамическим, чтобы API и пакетный скоринг работали с одним файлом.
        dynamic_shapes={"x": {0: torch.export.Dim("batch")}},
        opset_version=18,
        external_data=False,
        dynamo=True,
    )
    onnx.checker.check_model(onnx.load(onnx_path))


def load_test_matrix(input_path: str, preprocessor_path: str) -> np.ndarray:
    """Получить тестовую матрицу признаков тем же разбиением, что при обучении."""
    params = load_params()
    _, _, x_test, _, _, _ = split_data(input_path, params)
    preprocessor = joblib.load(preprocessor_path)
    return preprocessor.transform(x_test).astype(np.float32)


def validate_conversion(
    model: torch.nn.Module, onnx_path: str, matrix: np.ndarray
) -> dict:
    """Сравнить выходы PyTorch и ONNX Runtime на одних и тех же данных."""
    wrapper = ProbabilityWrapper(model).eval()
    with torch.no_grad():
        torch_output = wrapper(torch.from_numpy(matrix)).numpy().ravel()
    session = create_session(onnx_path)
    onnx_output = session.run(None, {"features": matrix})[0].ravel()
    difference = np.abs(torch_output - onnx_output)
    same_class = np.mean((torch_output >= 0.5) == (onnx_output >= 0.5))
    return {
        "rows": int(len(matrix)),
        "max_abs_diff": float(difference.max()),
        "mean_abs_diff": float(difference.mean()),
        "class_agreement": float(same_class),
        "passed": bool(difference.max() < TOLERANCE),
    }


def measure_latency(predict, matrix: np.ndarray, repeats: int = 200) -> float:
    """Вернуть медианное время одного вызова в миллисекундах."""
    for _ in range(10):
        predict(matrix)
    timings = []
    for _ in range(repeats):
        start = time.perf_counter()
        predict(matrix)
        timings.append((time.perf_counter() - start) * 1000)
    return float(np.median(timings))


def compare_speed(model: torch.nn.Module, onnx_path: str, matrix: np.ndarray) -> list:
    """Сравнить скорость инференса PyTorch и ONNX Runtime на CPU."""
    wrapper = ProbabilityWrapper(model).eval()
    session = create_session(onnx_path)

    def torch_predict(x):
        with torch.no_grad():
            return wrapper(torch.from_numpy(x))

    def onnx_predict(x):
        return session.run(None, {"features": x})

    rows = []
    for batch in (1, 64, 1024):
        part = matrix[:batch]
        torch_ms = measure_latency(torch_predict, part)
        onnx_ms = measure_latency(onnx_predict, part)
        rows.append(
            {
                "batch": batch,
                "torch_ms": round(torch_ms, 4),
                "onnx_ms": round(onnx_ms, 4),
                "speedup": round(torch_ms / onnx_ms, 2),
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Конвертация сети в ONNX.")
    parser.add_argument("--input", default="data/processed/credit_card.csv")
    parser.add_argument("--model", default="models/credit_nn.pt")
    parser.add_argument("--preprocessor", default="models/preprocessor.joblib")
    parser.add_argument("--output", default="models/credit_nn.onnx")
    parser.add_argument("--report", default="reports/onnx_validation.json")
    args = parser.parse_args()

    torch.set_num_threads(1)
    model = load_checkpoint(args.model)
    matrix = load_test_matrix(args.input, args.preprocessor)
    export_to_onnx(model, matrix.shape[1], args.output)
    validation = validate_conversion(model, args.output, matrix)
    speed = compare_speed(model, args.output, matrix)
    report = {"validation": validation, "cpu_speed": speed}
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not validation["passed"]:
        raise SystemExit("Конвертация не прошла проверку: выходы расходятся")


if __name__ == "__main__":
    main()
