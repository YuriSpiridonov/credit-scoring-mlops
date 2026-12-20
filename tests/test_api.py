"""Проверки API модели через TestClient."""

import pytest
from fastapi.testclient import TestClient

from src.api.app import app
from src.data.validation import TARGET, load_and_validate


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def rows():
    data = load_and_validate("UCI_Credit_Card.csv").drop(columns=[TARGET])
    return data.head(5).to_dict(orient="records")


def test_predict_returns_class_and_probability(client, rows):
    response = client.post("/predict", json=rows[0])
    assert response.status_code == 200
    body = response.json()
    assert body["prediction"] in {0, 1}
    assert 0 <= body["probability"] <= 1
    assert response.headers["x-model-version"] == body["model_version"]


def test_batch_matches_single(client, rows):
    batch = client.post("/predict/batch", json=rows).json()
    single = client.post("/predict", json=rows[2]).json()
    assert len(batch) == 5
    assert batch[2]["probability"] == pytest.approx(single["probability"])


def test_invalid_input_returns_422(client, rows):
    bad = dict(rows[0], AGE=5)
    assert client.post("/predict", json=bad).status_code == 422
    assert client.post("/predict/batch", json=[]).status_code == 422


def test_probes_and_metrics(client, rows):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").json()["status"] == "ready"
    client.post("/predict", json=rows[1])
    text = client.get("/metrics").text
    assert "model_predictions_total" in text
    assert 'http_requests_total{method="POST",path="/predict"' in text


def test_api_matches_offline_pipeline(client, rows):
    """API с Pydantic дает те же вероятности, что путь через Pandera."""
    import pandas as pd

    from src.data.validation import validate_features
    from src.models.inference import OnnxPredictor

    predictor = OnnxPredictor("models/credit_nn.onnx", "models/preprocessor.joblib")
    expected = predictor.predict_proba(validate_features(pd.DataFrame(rows)))
    actual = [
        item["probability"] for item in client.post("/predict/batch", json=rows).json()
    ]
    assert actual == pytest.approx(expected, abs=1e-6)
