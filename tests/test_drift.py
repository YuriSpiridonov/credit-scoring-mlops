"""Проверки мониторинга дрифта и A/B-сравнения."""

import numpy as np
import pandas as pd
import pytest

from src.data.validation import TARGET, load_and_validate
from src.models.inference import OnnxPredictor
from src.monitoring import evidently_drift
from src.monitoring.ab_test import compare
from src.monitoring.simulate_batch import make_batch


@pytest.fixture(scope="module")
def data():
    return load_and_validate("UCI_Credit_Card.csv")


@pytest.fixture(scope="module")
def predictor():
    return OnnxPredictor("models/credit_nn.onnx", "models/preprocessor.joblib")


def drift_summary(reference, current, predictor):
    reference = evidently_drift.score(reference, predictor)
    current = evidently_drift.score(current, predictor)
    snapshot = evidently_drift.build_report(reference, current, with_target=True)
    return evidently_drift.summarize(snapshot, reference, current, 0.77)


def test_scenarios_change_what_they_should(data):
    base = data.head(500)
    limits = make_batch(base, "limits", 500, seed=1, keep_target=True)
    concept = make_batch(base, "concept", 500, seed=1, keep_target=True)
    assert limits["LIMIT_BAL"].mean() > base["LIMIT_BAL"].mean() * 1.4
    # В сценарии concept признаки не меняются, меняются только исходы.
    same_rows = base.loc[concept.index]
    assert concept.drop(columns=[TARGET]).equals(same_rows.drop(columns=[TARGET]))
    assert not concept[TARGET].equals(same_rows[TARGET])


def test_no_drift_on_same_distribution(data, predictor):
    summary = drift_summary(data.iloc[:1500], data.iloc[1500:3000], predictor)
    assert not summary["dataset_drift"]
    assert summary["drifted_features"] == []
    assert summary["prediction_psi"] < 0.1


def test_limit_drift_is_detected(data, predictor):
    current = make_batch(data.iloc[1500:3000], "limits", 1500, 1, keep_target=True)
    summary = drift_summary(data.iloc[:1500], current, predictor)
    assert "LIMIT_BAL" in summary["drifted_features"]


def test_concept_drift_found_only_by_quality(data, predictor):
    current = make_batch(data.iloc[1500:3000], "concept", 1500, 1, keep_target=True)
    summary = drift_summary(data.iloc[:1500], current, predictor)
    assert summary["drifted_features"] == []
    assert summary["performance_decay"]
    assert summary["retrain_recommended"]


def test_push_metrics_names(monkeypatch):
    pushed = {}

    def fake_push(gateway, job, grouping_key, registry):
        pushed["job"] = job
        pushed["names"] = {metric.name for metric in registry.collect()}

    monkeypatch.setattr(evidently_drift, "push_to_gateway", fake_push)
    summary = {
        "dataset_drift": True,
        "share_drifted_columns": 0.4,
        "prediction_psi": 0.3,
        "timestamp": 1,
        "feature_scores": {"AGE": 0.2},
        "roc_auc": 0.7,
        "f1": 0.5,
        "reference_roc_auc": 0.77,
    }
    evidently_drift.push_metrics(summary, "localhost:9091", "test")
    assert pushed["job"] == "credit-drift"
    assert {
        "credit_drift_dataset_drift",
        "credit_drift_feature_score",
        "credit_model_roc_auc",
    } <= pushed["names"]


def test_ab_compare_finds_better_model():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 2000)
    random_model = rng.random(2000)
    good_model = np.clip(y * 0.6 + rng.random(2000) * 0.5, 0, 1)
    result = compare(pd.Series(y), random_model, good_model)
    assert result["winner"] == "B"
    assert result["roc_auc_difference_ci95"][0] > 0
