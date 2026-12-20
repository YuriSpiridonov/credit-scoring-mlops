"""Проверки шагов пайплайна переобучения без облака."""

from argparse import Namespace

import pytest

from src.data.validation import TARGET, load_and_validate
from src.models.inference import OnnxPredictor
from src.pipeline import retrain
from src.pipeline.checks import evaluate_candidate
from src.pipeline.storage import Storage

PREPROCESSOR = "models/preprocessor.joblib"


@pytest.fixture(scope="module")
def holdout():
    # Строки из тестовой части: модель их не видела при обучении.
    from src.monitoring.simulate_batch import holdout_rows

    return holdout_rows("data/processed/credit_card.csv")


def checks_by_name(results):
    return {item["name"]: item for item in results}


def test_same_model_is_accepted(holdout):
    model = OnnxPredictor("models/credit_nn.onnx", PREPROCESSOR)
    results = checks_by_name(
        evaluate_candidate(model, model, holdout, "reports/onnx_validation.json")
    )
    assert all(item["passed"] for item in results.values())
    assert results["not_worse_than_champion"]["value"] == 0


def test_worse_candidate_is_rejected(holdout):
    """Pruned-версия хуже по ROC-AUC на 0.009 и должна быть отклонена."""
    champion = OnnxPredictor("models/credit_nn.onnx", PREPROCESSOR)
    candidate = OnnxPredictor("models/credit_nn_pruned.onnx", PREPROCESSOR)
    results = checks_by_name(
        evaluate_candidate(champion, candidate, holdout, "reports/onnx_validation.json")
    )
    assert not results["not_worse_than_champion"]["passed"]


def test_split_holdout_is_deterministic(tmp_path):
    data = load_and_validate("UCI_Credit_Card.csv").head(200)
    path = tmp_path / "batch.csv"
    data.to_csv(path, index=False)
    holdout = retrain.split_holdout(path)
    rest = load_and_validate(path)
    assert set(holdout["ID"]).isdisjoint(rest["ID"])
    assert len(holdout) + len(rest) == 200
    assert (holdout["ID"] % 10 < 3).all()


def test_storage_and_new_data_count(tmp_path):
    storage = Storage(str(tmp_path))
    data = load_and_validate("UCI_Credit_Card.csv").head(50)
    for name in ("2026-12-01_a.csv", "2026-12-02_b.csv"):
        local = tmp_path / name
        data.to_csv(local, index=False)
        storage.upload(local, f"incoming/labeled/{name}")
    storage.write_json(retrain.STATE_KEY, {"batches": ["2026-12-01_a.csv"]})

    args = Namespace(storage=str(tmp_path), min_new_rows=40)
    result = retrain.count_new_data(args)
    assert result["new_batches"] == ["2026-12-02_b.csv"]
    assert result["new_rows"] == 50
    assert result["retrain"]


def test_emit_writes_xcom(tmp_path, monkeypatch):
    xcom = tmp_path / "xcom" / "return.json"
    monkeypatch.setenv("XCOM_PATH", str(xcom))
    retrain.emit({"retrain": True, "label": TARGET})
    assert '"retrain": true' in xcom.read_text(encoding="utf-8")
