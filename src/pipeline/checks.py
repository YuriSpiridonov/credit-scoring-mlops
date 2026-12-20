"""Автоматическое тестирование модели-кандидата перед выкаткой.

Кандидат (challenger) сравнивается с моделью из продакшена (champion).
Кандидат принимается, только если прошел все проверки. Пороги
вынесены в Thresholds, чтобы их было видно в одном месте.
"""

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from src.data.validation import TARGET
from src.models.inference import OnnxPredictor
from src.monitoring.ab_test import compare


@dataclass
class Thresholds:
    # Нижняя граница качества: базовая регрессия дает 0.743.
    min_roc_auc: float = 0.74
    # Кандидат может уступить чемпиону не больше 0.005 ROC-AUC.
    max_roc_auc_drop: float = 0.005
    # Доля одобрений не должна сдвинуться больше чем на 10 п.п.:
    # такой сдвиг меняет кредитную политику и требует решения людей.
    max_approval_shift: float = 0.10
    max_latency_ms: float = 1.0


def check(name: str, passed: bool, value, rule: str) -> dict:
    return {"name": name, "passed": bool(passed), "value": value, "rule": rule}


def single_row_latency_ms(predictor: OnnxPredictor, matrix: np.ndarray) -> float:
    row = matrix[:1]
    for _ in range(20):
        predictor.predict_matrix(row)
    timings = []
    for _ in range(200):
        start = time.perf_counter()
        predictor.predict_matrix(row)
        timings.append((time.perf_counter() - start) * 1000)
    return float(np.median(timings))


def evaluate_candidate(
    champion: OnnxPredictor,
    candidate: OnnxPredictor,
    holdout: pd.DataFrame,
    onnx_report_path: str | Path,
    thresholds: Thresholds = Thresholds(),
) -> list[dict]:
    """Выполнить проверки и вернуть их результаты."""
    results = []
    onnx_report = json.loads(Path(onnx_report_path).read_text(encoding="utf-8"))
    results.append(
        check(
            "onnx_conversion",
            onnx_report["validation"]["passed"],
            onnx_report["validation"]["max_abs_diff"],
            "выходы ONNX и PyTorch совпадают с допуском 1e-5",
        )
    )

    features = holdout.drop(columns=[TARGET])
    y = holdout[TARGET].to_numpy()
    prob_champion = champion.predict_proba(features)
    prob_candidate = candidate.predict_proba(features)

    results.append(
        check(
            "no_invalid_outputs",
            np.isfinite(prob_candidate).all()
            and ((prob_candidate >= 0) & (prob_candidate <= 1)).all(),
            int((~np.isfinite(prob_candidate)).sum()),
            "все вероятности конечны и лежат в [0, 1]",
        )
    )

    roc_auc = float(roc_auc_score(y, prob_candidate))
    results.append(
        check(
            "min_quality",
            roc_auc >= thresholds.min_roc_auc,
            round(roc_auc, 4),
            f"ROC-AUC >= {thresholds.min_roc_auc}",
        )
    )

    comparison = compare(y, prob_champion, prob_candidate)
    results.append(
        check(
            "not_worse_than_champion",
            comparison["roc_auc_difference"] >= -thresholds.max_roc_auc_drop,
            comparison["roc_auc_difference"],
            f"ROC-AUC кандидата - ROC-AUC чемпиона >= -{thresholds.max_roc_auc_drop}",
        )
    )

    shift = abs(
        comparison["model_b"]["approval_rate"] - comparison["model_a"]["approval_rate"]
    )
    results.append(
        check(
            "approval_rate_shift",
            shift <= thresholds.max_approval_shift,
            round(shift, 4),
            f"сдвиг доли одобрений <= {thresholds.max_approval_shift}",
        )
    )

    latency = single_row_latency_ms(candidate, candidate.transform(features.head(10)))
    results.append(
        check(
            "latency",
            latency <= thresholds.max_latency_ms,
            round(latency, 4),
            f"медиана задержки сети на одной записи <= {thresholds.max_latency_ms} мс",
        )
    )
    return results
