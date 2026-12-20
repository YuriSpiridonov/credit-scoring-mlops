"""Подготовка проверенного набора данных."""

import argparse
from pathlib import Path

from src.data.validation import load_and_validate


def prepare(input_path: str, output_path: str) -> None:
    """Проверить исходный CSV и сохранить чистую копию."""
    data = load_and_validate(input_path)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(output_path, index=False)
    print(f"Сохранено строк: {len(data)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Проверка и подготовка CSV.")
    parser.add_argument("--input", default="UCI_Credit_Card.csv")
    parser.add_argument("--output", default="data/processed/credit_card.csv")
    args = parser.parse_args()
    prepare(args.input, args.output)
