"""Проверка входных данных по правилам Pandera."""

from pathlib import Path

import pandas as pd
import pandera.pandas as pa

TARGET = "default.payment.next.month"
PAYMENT_COLUMNS = [f"PAY_{i}" for i in [0, 2, 3, 4, 5, 6]]
BILL_COLUMNS = [f"BILL_AMT{i}" for i in range(1, 7)]
PAYMENT_AMOUNT_COLUMNS = [f"PAY_AMT{i}" for i in range(1, 7)]
REQUIRED_COLUMNS = [
    "ID",
    "LIMIT_BAL",
    "SEX",
    "EDUCATION",
    "MARRIAGE",
    "AGE",
    *PAYMENT_COLUMNS,
    *BILL_COLUMNS,
    *[f"PAY_AMT{i}" for i in range(1, 7)],
    TARGET,
]
FEATURE_COLUMNS = [column for column in REQUIRED_COLUMNS if column != TARGET]


def build_schema(include_target: bool = True) -> pa.DataFrameSchema:
    """Вернуть схему с типами и допустимыми диапазонами."""
    columns = {
        "ID": pa.Column(int, checks=pa.Check.ge(1), nullable=False),
        "LIMIT_BAL": pa.Column(float, checks=pa.Check.gt(0), nullable=False),
        "SEX": pa.Column(int, checks=pa.Check.isin([1, 2]), nullable=False),
        "EDUCATION": pa.Column(int, checks=pa.Check.between(0, 6), nullable=False),
        "MARRIAGE": pa.Column(int, checks=pa.Check.between(0, 3), nullable=False),
        "AGE": pa.Column(int, checks=pa.Check.between(18, 100), nullable=False),
    }
    if include_target:
        columns[TARGET] = pa.Column(int, checks=pa.Check.isin([0, 1]), nullable=False)
    for column in PAYMENT_COLUMNS:
        columns[column] = pa.Column(
            int, checks=pa.Check.between(-3, 10), nullable=False
        )
    for column in PAYMENT_AMOUNT_COLUMNS:
        columns[column] = pa.Column(float, checks=pa.Check.ge(0), nullable=False)
    for column in BILL_COLUMNS:
        columns[column] = pa.Column(
            float, checks=pa.Check.between(-1_000_000, 2_000_000), nullable=False
        )
    return pa.DataFrameSchema(columns, strict=True, coerce=True)


def validate_data(data: pd.DataFrame) -> pd.DataFrame:
    """Проверить таблицу и вернуть нормализованный DataFrame."""
    missing = sorted(set(REQUIRED_COLUMNS) - set(data.columns))
    if missing:
        raise ValueError(f"Отсутствуют обязательные столбцы: {missing}")
    return build_schema().validate(data[REQUIRED_COLUMNS])


def validate_features(data: pd.DataFrame) -> pd.DataFrame:
    """Проверить признаки запроса без целевой переменной."""
    missing = sorted(set(FEATURE_COLUMNS) - set(data.columns))
    if missing:
        raise ValueError(f"Отсутствуют обязательные поля: {missing}")
    return build_schema(include_target=False).validate(data[FEATURE_COLUMNS])


def load_and_validate(path: str | Path) -> pd.DataFrame:
    """Загрузить CSV и выполнить проверку."""
    data = pd.read_csv(path)
    return validate_data(data)
