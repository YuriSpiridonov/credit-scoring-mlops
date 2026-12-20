"""Минимальные тесты правил данных и feature engineering."""

import pytest

from src.monitoring.check_drift import request_probability
from src.data.validation import TARGET, load_and_validate, validate_data
from src.features import make_features
from src.monitoring.drift import psi


def test_source_data_is_valid():
    data = load_and_validate("UCI_Credit_Card.csv")
    assert len(data) == 30000
    assert set(data[TARGET].unique()) == {0, 1}


def test_invalid_age_fails():
    data = load_and_validate("UCI_Credit_Card.csv").head(1)
    data.loc[data.index[0], "AGE"] = 5
    with pytest.raises(Exception):
        validate_data(data)


def test_features_and_psi():
    data = load_and_validate("UCI_Credit_Card.csv").head(20)
    features, target = make_features(data)
    assert "BILL_TO_LIMIT" in features
    assert len(target) == 20
    assert psi(features["AGE"].to_numpy(), features["AGE"].to_numpy()) == pytest.approx(
        0
    )


def test_request_probability(monkeypatch):
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"prediction": 0, "probability": 0.25}

    def fake_post(url, json, timeout):
        assert url == "http://localhost:8000/predict"
        assert json == {"AGE": 40}
        assert timeout == 5
        return Response()

    monkeypatch.setattr("src.monitoring.check_drift.requests.post", fake_post)
    assert request_probability("http://localhost:8000", {"AGE": 40}, 5) == 0.25
