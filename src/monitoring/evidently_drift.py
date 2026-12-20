"""Мониторинг дрифта данных и качества модели на Evidently AI.

Скрипт сравнивает новую партию заявок (current) с эталонной выборкой
(reference) и проверяет три вида изменений:

1. Data drift - сдвиг распределений входных признаков.
2. Prediction drift - сдвиг распределения вероятностей модели (PSI).
3. Concept drift и падение качества - если в партии уже есть исходы
   (клиент допустил дефолт или нет), считаем ROC-AUC и сравниваем
   с ROC-AUC при обучении.

Результат: HTML-отчет Evidently, JSON-сводка и метрики в Prometheus
Pushgateway. По метрикам работают алерты и триггер переобучения.
"""

import argparse
import json
import time
from pathlib import Path

import pandas as pd
from evidently import BinaryClassification, DataDefinition, Dataset, Report
from evidently.presets import ClassificationPreset, DataDriftPreset
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway
from sklearn.metrics import f1_score, roc_auc_score

from src.data.validation import (
    BILL_COLUMNS,
    PAYMENT_AMOUNT_COLUMNS,
    PAYMENT_COLUMNS,
    TARGET,
    load_and_validate,
    validate_data,
)
from src.models.inference import OnnxPredictor
from src.monitoring.drift import psi

NUMERICAL = ["LIMIT_BAL", "AGE", *BILL_COLUMNS, *PAYMENT_AMOUNT_COLUMNS]
CATEGORICAL = ["SEX", "EDUCATION", "MARRIAGE", *PAYMENT_COLUMNS]

# Порог 0.1 для обеих мер расстояния взят по умолчанию Evidently.
# Дрифт набора объявляем, если сдвинулась треть признаков: у нас 23
# признака, и сдвиг 2-3 из них обычно не меняет качество модели.
FEATURE_THRESHOLD = 0.1
DATASET_DRIFT_SHARE = 0.3
# PSI больше 0.2 в кредитном скоринге принято считать значимым сдвигом.
PSI_THRESHOLD = 0.2


def score(data: pd.DataFrame, predictor: OnnxPredictor, threshold: float = 0.5):
    """Добавить к таблице вероятность и класс модели."""
    result = data.drop(columns=["ID"], errors="ignore").copy()
    result["probability"] = predictor.predict_proba(data)
    result["prediction"] = (result["probability"] >= threshold).astype(int)
    return result


def data_definition(with_target: bool) -> DataDefinition:
    classification = None
    if with_target:
        classification = [
            BinaryClassification(
                target=TARGET,
                prediction_labels="prediction",
                prediction_probas="probability",
            )
        ]
    return DataDefinition(
        numerical_columns=NUMERICAL + ["probability"],
        categorical_columns=CATEGORICAL,
        classification=classification,
    )


def build_report(reference: pd.DataFrame, current: pd.DataFrame, with_target: bool):
    """Собрать отчет Evidently: дрифт признаков и прогноза, качество."""
    metrics = [
        DataDriftPreset(
            columns=NUMERICAL + CATEGORICAL + ["probability"],
            num_method="wasserstein",
            cat_method="jensenshannon",
            threshold=FEATURE_THRESHOLD,
            drift_share=DATASET_DRIFT_SHARE,
        )
    ]
    if with_target:
        metrics.append(ClassificationPreset())
    definition = data_definition(with_target)
    report = Report(metrics)
    return report.run(
        Dataset.from_pandas(current, data_definition=definition),
        Dataset.from_pandas(reference, data_definition=definition),
    )


def feature_scores(snapshot) -> dict[str, float]:
    """Достать из отчета оценку дрифта по каждому столбцу."""
    scores = {}
    for metric in snapshot.dict()["metrics"]:
        config = metric["config"]
        if config.get("type", "").endswith("ValueDrift"):
            scores[config["column"]] = float(metric["value"])
    return scores


def summarize(
    snapshot,
    reference: pd.DataFrame,
    current: pd.DataFrame,
    reference_roc_auc: float | None,
) -> dict:
    """Свести результаты в словарь для JSON, метрик и решений DAG."""
    scores = feature_scores(snapshot)
    probability_score = scores.pop("probability", 0.0)
    drifted = sorted(
        name for name, value in scores.items() if value >= FEATURE_THRESHOLD
    )
    share = len(drifted) / len(scores) if scores else 0.0
    prediction_psi = psi(reference["probability"], current["probability"])

    summary = {
        "timestamp": int(time.time()),
        "reference_rows": len(reference),
        "current_rows": len(current),
        "feature_scores": {k: round(v, 4) for k, v in sorted(scores.items())},
        "drifted_features": drifted,
        "share_drifted_columns": round(share, 4),
        "dataset_drift": share >= DATASET_DRIFT_SHARE,
        "prediction_wasserstein": round(probability_score, 4),
        "prediction_psi": round(prediction_psi, 4),
        "prediction_drift": prediction_psi >= PSI_THRESHOLD,
        "positive_share_reference": round(float(reference["prediction"].mean()), 4),
        "positive_share_current": round(float(current["prediction"].mean()), 4),
        "reference_roc_auc": reference_roc_auc,
        "roc_auc": None,
        "f1": None,
        "performance_decay": False,
    }
    if TARGET in current and current[TARGET].nunique() == 2:
        roc_auc = roc_auc_score(current[TARGET], current["probability"])
        summary["roc_auc"] = round(float(roc_auc), 4)
        summary["f1"] = round(
            float(f1_score(current[TARGET], current["prediction"])), 4
        )
        summary["target_share_reference"] = round(float(reference[TARGET].mean()), 4)
        summary["target_share_current"] = round(float(current[TARGET].mean()), 4)
        if reference_roc_auc is not None:
            summary["performance_decay"] = roc_auc < reference_roc_auc - 0.03
    summary["retrain_recommended"] = bool(
        summary["dataset_drift"]
        or summary["prediction_drift"]
        or summary["performance_decay"]
    )
    return summary


def push_metrics(summary: dict, gateway: str, environment: str) -> None:
    """Отправить сводку в Pushgateway, откуда ее заберет Prometheus."""
    registry = CollectorRegistry()

    def gauge(name, description, value, labels=None):
        metric = Gauge(name, description, list(labels or {}), registry=registry)
        (metric.labels(**labels) if labels else metric).set(value)

    gauge(
        "credit_drift_dataset_drift",
        "Дрифт набора (1 - есть)",
        summary["dataset_drift"],
    )
    gauge(
        "credit_drift_share_drifted_columns",
        "Доля признаков с дрифтом",
        summary["share_drifted_columns"],
    )
    gauge("credit_drift_prediction_psi", "PSI вероятностей", summary["prediction_psi"])
    gauge(
        "credit_drift_last_run_timestamp_seconds",
        "Время последней проверки",
        summary["timestamp"],
    )
    feature = Gauge(
        "credit_drift_feature_score",
        "Оценка дрифта признака",
        ["feature"],
        registry=registry,
    )
    for name, value in summary["feature_scores"].items():
        feature.labels(feature=name).set(value)
    if summary["roc_auc"] is not None:
        gauge("credit_model_roc_auc", "ROC-AUC на свежих данных", summary["roc_auc"])
        gauge("credit_model_f1", "F1 на свежих данных", summary["f1"])
    if summary["reference_roc_auc"] is not None:
        gauge(
            "credit_model_reference_roc_auc",
            "ROC-AUC при обучении",
            summary["reference_roc_auc"],
        )
    push_to_gateway(
        gateway,
        job="credit-drift",
        grouping_key={"environment": environment},
        registry=registry,
    )


def run(
    reference_path: str,
    current_path: str,
    model_path: str,
    preprocessor_path: str,
    output_dir: str,
    metrics_path: str | None = None,
    pushgateway: str | None = None,
    environment: str = "local",
) -> dict:
    predictor = OnnxPredictor(model_path, preprocessor_path)
    reference = score(load_and_validate(reference_path), predictor)
    current_raw = pd.read_csv(current_path)
    with_target = TARGET in current_raw
    if not with_target:
        # Партия без исходов: подставляем пустой столбец, чтобы прошла
        # проверка схемы, и убираем его после.
        current_raw[TARGET] = 0
    current = score(validate_data(current_raw), predictor)
    if not with_target:
        current = current.drop(columns=[TARGET])
        reference_for_report = reference.drop(columns=[TARGET])
    else:
        reference_for_report = reference

    reference_roc_auc = None
    if metrics_path and Path(metrics_path).exists():
        reference_roc_auc = json.loads(Path(metrics_path).read_text())["roc_auc"]
        reference_roc_auc = round(float(reference_roc_auc), 4)

    snapshot = build_report(reference_for_report, current, with_target)
    summary = summarize(snapshot, reference, current, reference_roc_auc)

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    name = Path(current_path).stem
    snapshot.save_html(str(output / f"{name}.html"))
    (output / f"{name}.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    if pushgateway:
        push_metrics(summary, pushgateway, environment)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Проверка дрифта на Evidently.")
    parser.add_argument("--reference", default="data/processed/credit_card.csv")
    parser.add_argument("--current", required=True)
    parser.add_argument("--model", default="models/credit_nn.onnx")
    parser.add_argument("--preprocessor", default="models/preprocessor.joblib")
    parser.add_argument("--metrics", default="metrics_nn.json")
    parser.add_argument("--output-dir", default="reports/drift")
    parser.add_argument("--pushgateway", default="")
    parser.add_argument("--environment", default="local")
    args = parser.parse_args()
    summary = run(
        args.reference,
        args.current,
        args.model,
        args.preprocessor,
        args.output_dir,
        args.metrics,
        args.pushgateway or None,
        args.environment,
    )
    short = {k: v for k, v in summary.items() if k != "feature_scores"}
    print(json.dumps(short, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
