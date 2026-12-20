"""Оптимизация сети: динамическая квантизация и структурный pruning.

Квантизация переводит веса линейных слоев в int8 средствами ONNX Runtime.
Pruning удаляет часть нейронов скрытых слоев целиком. Обнуление отдельных
весов (unstructured pruning) не ускоряет плотное умножение матриц на CPU,
поэтому здесь используется структурный вариант: сеть становится меньше.
"""

import argparse
import json
import os
from pathlib import Path

import joblib
import numpy as np
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from onnxruntime.quantization.shape_inference import quant_pre_process
from sklearn.metrics import roc_auc_score
from torch import nn

from src.models.inference import create_session
from src.models.nn import CreditNet, load_checkpoint
from src.models.onnx_conversion import export_to_onnx, measure_latency
from src.models.train import load_params
from src.models.train_nn import split_data


def quantize(onnx_path: str, output_path: str) -> None:
    """Сохранить int8-версию модели с динамической квантизацией активаций.

    Перед квантизацией граф проходит pre-processing (вывод форм и
    упрощение), как рекомендует документация ONNX Runtime.
    """
    prepared_path = output_path.replace(".onnx", "_prep.onnx")
    quant_pre_process(onnx_path, prepared_path)
    quantize_dynamic(prepared_path, output_path, weight_type=QuantType.QInt8)
    Path(prepared_path).unlink()


def neuron_importance(linear: nn.Linear) -> torch.Tensor:
    """Важность нейрона: L1-норма его входящих весов."""
    return linear.weight.abs().sum(dim=1)


def prune_structured(model: CreditNet, keep_ratio: float) -> CreditNet:
    """Удалить наименее важные нейроны в каждом скрытом слое.

    Сеть устроена как Linear -> BatchNorm -> ReLU -> Dropout. Для каждого
    скрытого слоя режем строки Linear, параметры BatchNorm и столбцы
    следующего Linear.
    """
    modules = list(model.layers)
    linears = [m for m in modules if isinstance(m, nn.Linear)]
    norms = [m for m in modules if isinstance(m, nn.BatchNorm1d)]
    dropout = next(m.p for m in modules if isinstance(m, nn.Dropout))

    kept_indices = []
    for linear in linears[:-1]:
        keep = max(1, int(linear.out_features * keep_ratio))
        order = torch.argsort(neuron_importance(linear), descending=True)
        kept_indices.append(torch.sort(order[:keep]).values)

    hidden = tuple(len(index) for index in kept_indices)
    pruned = CreditNet(linears[0].in_features, hidden, dropout)
    new_linears = [m for m in pruned.layers if isinstance(m, nn.Linear)]
    new_norms = [m for m in pruned.layers if isinstance(m, nn.BatchNorm1d)]

    previous_index = torch.arange(linears[0].in_features)
    with torch.no_grad():
        for i, (old, new) in enumerate(zip(linears, new_linears)):
            rows = kept_indices[i] if i < len(kept_indices) else torch.arange(1)
            new.weight.copy_(old.weight[rows][:, previous_index])
            new.bias.copy_(old.bias[rows])
            if i < len(norms):
                for name in ("weight", "bias", "running_mean", "running_var"):
                    getattr(new_norms[i], name).copy_(getattr(norms[i], name)[rows])
            previous_index = rows
    return pruned


def fine_tune(model: CreditNet, x: np.ndarray, y: np.ndarray, epochs: int) -> None:
    """Дообучить сеть после pruning, чтобы вернуть часть качества."""
    positive_weight = (y == 0).sum() / (y == 1).sum()
    loss_fn = nn.BCEWithLogitsLoss(
        pos_weight=torch.tensor([positive_weight], dtype=torch.float32)
    )
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-4)
    dataset = torch.utils.data.TensorDataset(
        torch.from_numpy(x), torch.from_numpy(y.astype(np.float32)).unsqueeze(1)
    )
    loader = torch.utils.data.DataLoader(dataset, batch_size=256, shuffle=True)
    model.train()
    for _ in range(epochs):
        for batch_x, batch_y in loader:
            optimizer.zero_grad()
            loss_fn(model(batch_x), batch_y).backward()
            optimizer.step()
    model.eval()


def evaluate(onnx_path: str, matrix: np.ndarray, y_test, reference: np.ndarray):
    """Посчитать размер, качество, расхождение с fp32 и задержку модели."""
    session = create_session(onnx_path, threads=1)
    probabilities = session.run(None, {"features": matrix})[0].ravel()

    def predict(x):
        return session.run(None, {"features": x})

    return {
        "size_kb": round(os.path.getsize(onnx_path) / 1024, 1),
        "roc_auc": round(float(roc_auc_score(y_test, probabilities)), 4),
        "max_abs_diff_vs_fp32": round(
            float(np.abs(probabilities - reference).max()), 5
        ),
        "class_agreement_vs_fp32": round(
            float(np.mean((probabilities >= 0.5) == (reference >= 0.5))), 4
        ),
        "latency_ms_batch_1": round(measure_latency(predict, matrix[:1], 500), 4),
        "latency_ms_batch_1024": round(measure_latency(predict, matrix[:1024]), 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Квантизация и pruning сети.")
    parser.add_argument("--input", default="data/processed/credit_card.csv")
    parser.add_argument("--model", default="models/credit_nn.pt")
    parser.add_argument("--preprocessor", default="models/preprocessor.joblib")
    parser.add_argument("--onnx", default="models/credit_nn.onnx")
    parser.add_argument("--keep-ratio", type=float, default=0.5)
    parser.add_argument("--report", default="reports/optimization.json")
    args = parser.parse_args()

    params = load_params()
    torch.manual_seed(params["random_state"])
    x_train, _, x_test, y_train, _, y_test = split_data(args.input, params)
    preprocessor = joblib.load(args.preprocessor)
    train_matrix = preprocessor.transform(x_train).astype(np.float32)
    test_matrix = preprocessor.transform(x_test).astype(np.float32)

    int8_path = args.onnx.replace(".onnx", "_int8.onnx")
    pruned_path = args.onnx.replace(".onnx", "_pruned.onnx")
    quantize(args.onnx, int8_path)

    pruned = prune_structured(load_checkpoint(args.model), args.keep_ratio)
    fine_tune(pruned, train_matrix, y_train.to_numpy(), epochs=3)
    export_to_onnx(pruned, test_matrix.shape[1], pruned_path)

    reference = (
        create_session(args.onnx).run(None, {"features": test_matrix})[0].ravel()
    )
    report = {
        "fp32": evaluate(args.onnx, test_matrix, y_test, reference),
        "int8_dynamic": evaluate(int8_path, test_matrix, y_test, reference),
        f"pruned_{int(args.keep_ratio * 100)}pct": evaluate(
            pruned_path, test_matrix, y_test, reference
        ),
    }
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
