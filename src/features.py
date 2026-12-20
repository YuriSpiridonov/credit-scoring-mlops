"""Feature engineering для модели дефолта."""

import pandas as pd

from src.data.validation import BILL_COLUMNS, PAYMENT_COLUMNS, TARGET


def make_features(data: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Создать агрегаты истории и отделить целевой признак."""
    result = data.drop(columns=["ID", TARGET], errors="ignore").copy()
    result["BILL_AMT_MEAN"] = result[BILL_COLUMNS].mean(axis=1)
    result["PAY_AMT_MEAN"] = result[[f"PAY_AMT{i}" for i in range(1, 7)]].mean(axis=1)
    result["PAYMENT_DELAY_COUNT"] = (result[PAYMENT_COLUMNS] > 0).sum(axis=1)
    result["BILL_TO_LIMIT"] = result["BILL_AMT_MEAN"] / result["LIMIT_BAL"].clip(
        lower=1
    )
    result["AGE_BIN"] = pd.cut(
        result["AGE"],
        bins=[17, 25, 35, 50, 100],
        labels=["18-25", "26-35", "36-50", "51+"],
    ).astype(str)
    target = data[TARGET].astype(int) if TARGET in data else pd.Series(dtype=int)
    return result, target
