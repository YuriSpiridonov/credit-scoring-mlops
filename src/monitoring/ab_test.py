"""A/B-сравнение двух версий модели.

Онлайн-часть A/B-теста делает Istio: он делит трафик между версиями
(scripts/deploy/rollout.py ab), а Prometheus считает прогнозы каждой
версии. Исходы по кредитам приходят через месяцы, поэтому решение о
качестве принимается на размеченных данных этим скриптом.

Проверки:
  - разница ROC-AUC с 95% доверительным интервалом (bootstrap);
  - тест Макнемара: отличаются ли ошибки моделей на одних клиентах;
  - разница доли одобрений (z-тест для двух долей), она важна бизнесу.

Модель задается строкой "тип:путь": onnx:models/credit_nn.onnx или
sklearn:models/credit_default.joblib.
"""

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
from sklearn.metrics import f1_score, roc_auc_score
from statsmodels.stats.contingency_tables import mcnemar
from statsmodels.stats.proportion import proportions_ztest

from src.data.validation import TARGET, load_and_validate
from src.features import make_features
from src.models.inference import OnnxPredictor
from src.monitoring.simulate_batch import holdout_rows


def load_scorer(spec: str, preprocessor_path: str):
    """Вернуть функцию, которая считает вероятности дефолта."""
    kind, path = spec.split(":", 1)
    if kind == "onnx":
        predictor = OnnxPredictor(path, preprocessor_path)
        return predictor.predict_proba
    if kind == "sklearn":
        model = joblib.load(path)
        return lambda data: model.predict_proba(make_features(data)[0])[:, 1]
    raise ValueError(f"Неизвестный тип модели: {kind}")


def bootstrap_auc_difference(y, prob_a, prob_b, rounds: int = 1000, seed: int = 42):
    """Распределение разницы ROC-AUC (B - A) на bootstrap-выборках."""
    rng = np.random.default_rng(seed)
    y = np.asarray(y)
    differences = []
    for _ in range(rounds):
        index = rng.integers(0, len(y), len(y))
        if len(np.unique(y[index])) < 2:
            continue
        differences.append(
            roc_auc_score(y[index], prob_b[index])
            - roc_auc_score(y[index], prob_a[index])
        )
    return np.array(differences)


def compare(y, prob_a, prob_b, threshold: float = 0.5) -> dict:
    y = np.asarray(y)
    pred_a, pred_b = prob_a >= threshold, prob_b >= threshold
    differences = bootstrap_auc_difference(y, prob_a, prob_b)
    low, high = np.percentile(differences, [2.5, 97.5])

    correct_a, correct_b = pred_a == y, pred_b == y
    table = [
        [np.sum(correct_a & correct_b), np.sum(correct_a & ~correct_b)],
        [np.sum(~correct_a & correct_b), np.sum(~correct_a & ~correct_b)],
    ]
    # Если модели ни разу не разошлись, различий нет и p-value равно 1.
    if table[0][1] + table[1][0] == 0:
        mcnemar_p = 1.0
    else:
        mcnemar_p = mcnemar(table, exact=False, correction=True).pvalue

    approved = [int(np.sum(~pred_a)), int(np.sum(~pred_b))]
    _, approval_p = proportions_ztest(approved, [len(y), len(y)])

    auc_a, auc_b = roc_auc_score(y, prob_a), roc_auc_score(y, prob_b)
    return {
        "rows": int(len(y)),
        "model_a": {
            "roc_auc": round(auc_a, 4),
            "f1": round(f1_score(y, pred_a), 4),
            "approval_rate": round(approved[0] / len(y), 4),
        },
        "model_b": {
            "roc_auc": round(auc_b, 4),
            "f1": round(f1_score(y, pred_b), 4),
            "approval_rate": round(approved[1] / len(y), 4),
        },
        "roc_auc_difference": round(auc_b - auc_a, 4),
        "roc_auc_difference_ci95": [round(low, 4), round(high, 4)],
        "mcnemar_p_value": round(float(mcnemar_p), 6),
        "approval_rate_p_value": round(float(approval_p), 6),
        # B выигрывает, только если весь интервал разницы выше нуля.
        "winner": "B" if low > 0 else ("A" if high < 0 else "нет значимой разницы"),
    }


def to_markdown(result: dict, name_a: str, name_b: str) -> str:
    a, b = result["model_a"], result["model_b"]
    low, high = result["roc_auc_difference_ci95"]
    return "\n".join(
        [
            "# A/B-сравнение моделей",
            "",
            f"- A: `{name_a}`",
            f"- B: `{name_b}`",
            f"- Размеченных клиентов: {result['rows']}",
            "",
            "| Метрика | A | B |",
            "|---|---:|---:|",
            f"| ROC-AUC | {a['roc_auc']} | {b['roc_auc']} |",
            f"| F1 | {a['f1']} | {b['f1']} |",
            f"| Доля одобрений | {a['approval_rate']:.2%} | {b['approval_rate']:.2%} |",
            "",
            f"- Разница ROC-AUC (B - A): {result['roc_auc_difference']}, "
            f"95% интервал [{low}, {high}]",
            f"- Тест Макнемара, p-value: {result['mcnemar_p_value']}",
            f"- Разница доли одобрений, p-value: {result['approval_rate_p_value']}",
            f"- Итог: {result['winner']}",
            "",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="A/B-сравнение двух моделей.")
    parser.add_argument("--model-a", default="sklearn:models/credit_default.joblib")
    parser.add_argument("--model-b", default="onnx:models/credit_nn.onnx")
    parser.add_argument("--preprocessor", default="models/preprocessor.joblib")
    parser.add_argument("--data", default="", help="CSV с исходами; иначе test-часть")
    parser.add_argument("--input", default="data/processed/credit_card.csv")
    parser.add_argument("--output", default="reports/ab_test")
    args = parser.parse_args()

    if args.data:
        data = load_and_validate(args.data)
    else:
        data = holdout_rows(args.input)
    features = data.drop(columns=[TARGET])
    prob_a = np.asarray(load_scorer(args.model_a, args.preprocessor)(features))
    prob_b = np.asarray(load_scorer(args.model_b, args.preprocessor)(features))
    result = compare(data[TARGET].to_numpy(), prob_a, prob_b)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.with_suffix(".json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    output.with_suffix(".md").write_text(
        to_markdown(result, args.model_a, args.model_b), encoding="utf-8"
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
