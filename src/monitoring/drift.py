"""Расчёт Population Stability Index (PSI)."""

import numpy as np


def psi(reference: np.ndarray, current: np.ndarray, bins: int = 10) -> float:
    """Сравнить два распределения: PSI меньше 0.1 означает малый сдвиг."""
    reference = np.asarray(reference, dtype=float)
    current = np.asarray(current, dtype=float)
    if reference.size == 0 or current.size == 0:
        raise ValueError("Выборки для расчёта PSI не должны быть пустыми")
    if bins < 2:
        raise ValueError("Количество интервалов PSI должно быть не меньше двух")
    if not np.isfinite(reference).all() or not np.isfinite(current).all():
        raise ValueError("Выборки для расчёта PSI должны содержать только числа")
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
    if len(edges) < 2:
        return 0.0
    expected, _ = np.histogram(reference, bins=edges)
    actual, _ = np.histogram(current, bins=edges)
    expected = np.clip(expected / len(reference), 1e-6, None)
    actual = np.clip(actual / len(current), 1e-6, None)
    return float(np.sum((actual - expected) * np.log(actual / expected)))
