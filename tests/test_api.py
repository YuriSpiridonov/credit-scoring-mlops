"""Проверки FastAPI endpoint модели."""

from src.api.app import predict
from src.data.validation import load_and_validate


def test_predict_returns_class_and_probability():
    """Endpoint возвращает класс и вероятность для валидной записи."""
    payload = load_and_validate("UCI_Credit_Card.csv").iloc[0].to_dict()
    result = predict(payload)
    assert set(result) == {"prediction", "probability"}
    assert result["prediction"] in {0, 1}
    assert 0 <= result["probability"] <= 1
