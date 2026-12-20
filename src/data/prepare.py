"""Подготовка проверенного набора данных."""

import argparse
from pathlib import Path

import pandas as pd

from src.data.validation import load_and_validate


def prepare(input_path: str, output_path: str, incoming_dir: str | None = None) -> None:
    """Проверить исходный CSV и новые размеченные партии, сохранить общий набор.

    Новые партии лежат в data/incoming (каталог под контролем DVC).
    Если клиент встречается повторно, берем последнюю запись: у нее
    более свежий исход.
    """
    parts = [load_and_validate(input_path)]
    if incoming_dir and Path(incoming_dir).exists():
        for path in sorted(Path(incoming_dir).glob("*.csv")):
            parts.append(load_and_validate(path))
            print(f"Добавлена партия {path.name}: {len(parts[-1])} строк")
    data = pd.concat(parts, ignore_index=True)
    data = data.drop_duplicates(subset="ID", keep="last").reset_index(drop=True)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(output_path, index=False)
    print(f"Сохранено строк: {len(data)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Проверка и подготовка CSV.")
    parser.add_argument("--input", default="UCI_Credit_Card.csv")
    parser.add_argument("--incoming", default="data/incoming")
    parser.add_argument("--output", default="data/processed/credit_card.csv")
    args = parser.parse_args()
    prepare(args.input, args.output, args.incoming)
