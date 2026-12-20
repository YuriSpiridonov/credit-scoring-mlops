"""Краткий воспроизводимый отчёт по исследованию данных."""

import argparse
import json
from pathlib import Path

from src.data.validation import TARGET, load_and_validate


def build_report(input_path: str | Path) -> dict:
    """Сформировать основные показатели набора данных."""
    data = load_and_validate(input_path)
    target_distribution = data[TARGET].value_counts(normalize=True).sort_index()
    numeric_summary = data[["LIMIT_BAL", "AGE", "BILL_AMT1", "PAY_AMT1"]].describe()
    return {
        "rows": len(data),
        "columns": len(data.columns),
        "missing_values": int(data.isna().sum().sum()),
        "target_distribution": {
            str(key): round(float(value), 4)
            for key, value in target_distribution.items()
        },
        "numeric_summary": {
            column: {key: round(float(value), 2) for key, value in values.items()}
            for column, values in numeric_summary.to_dict().items()
        },
    }


def main() -> None:
    """Вывести отчёт EDA в формате JSON."""
    parser = argparse.ArgumentParser(description="Сводный EDA-отчёт по CSV.")
    parser.add_argument("--input", default="UCI_Credit_Card.csv")
    args = parser.parse_args()
    print(json.dumps(build_report(args.input), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
