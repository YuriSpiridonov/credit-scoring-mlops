"""Проверка дрейфа вероятностей через API модели.

Скрипт сравнивает вероятности развернутого API с вероятностями той же
ONNX-модели, посчитанными локально. Большой PSI означает, что в API
работает не та версия модели или препроцессора.
"""

import argparse
import json
from pathlib import Path

import requests

from src.data.validation import TARGET, load_and_validate
from src.models.inference import OnnxPredictor
from src.monitoring.drift import psi


def request_probability(base_url: str, payload: dict, timeout: float = 10.0) -> float:
    """Отправить одну запись в API и вернуть вероятность дефолта."""
    response = requests.post(
        f"{base_url.rstrip('/')}/predict",
        json=payload,
        timeout=timeout,
    )
    response.raise_for_status()
    result = response.json()
    probability = result.get("probability")
    if not isinstance(probability, (int, float)) or not 0 <= probability <= 1:
        raise ValueError("API вернуло некорректную вероятность.")
    return float(probability)


def calculate_drift(
    input_path: str | Path,
    model_path: str | Path,
    base_url: str,
    preprocessor_path: str | Path = "models/preprocessor.joblib",
    sample_size: int = 100,
) -> float:
    """Сравнить вероятности локальной модели и API на части набора данных."""
    if sample_size < 2:
        raise ValueError("Размер выборки должен быть не меньше двух строк.")

    data = load_and_validate(input_path)
    if len(data) < sample_size * 2:
        raise ValueError("В наборе данных недостаточно строк для двух выборок.")

    reference_data = data.iloc[:sample_size]
    current_data = data.iloc[-sample_size:]
    predictor = OnnxPredictor(str(model_path), str(preprocessor_path))
    reference_probabilities = predictor.predict_proba(reference_data)
    # В API уходят только признаки заявки, без целевой переменной.
    current_probabilities = [
        request_probability(base_url, row.drop(labels=[TARGET]).to_dict())
        for _, row in current_data.iterrows()
    ]
    return psi(reference_probabilities, current_probabilities)


def main() -> None:
    """Запустить проверку дрейфа из командной строки."""
    parser = argparse.ArgumentParser(description="Проверка дрейфа модели через API.")
    parser.add_argument("--input", default="UCI_Credit_Card.csv")
    parser.add_argument("--model", default="models/credit_nn.onnx")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--sample-size", type=int, default=100)
    args = parser.parse_args()

    try:
        drift = calculate_drift(
            args.input,
            args.model,
            args.base_url,
            args.sample_size,
        )
    except (OSError, ValueError, requests.RequestException) as error:
        parser.error(str(error))
    print(json.dumps({"psi": drift}, ensure_ascii=False))


if __name__ == "__main__":
    main()
