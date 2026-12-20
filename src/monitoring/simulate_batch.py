"""Генерация новых партий заявок для проверки мониторинга дрифта.

Реального потока заявок у проекта нет, поэтому партии строятся из
тестовой части набора UCI (модель ее не видела при обучении).
Сценарии моделируют типичные для банка изменения:

  none       - без изменений, контроль ложных срабатываний;
  limits     - банк поднял кредитные лимиты в 1.5 раза (data drift);
  crisis     - кризис: больше задержек платежей и меньше выплат
               (data drift и рост доли дефолтов);
  concept    - распределения признаков те же, но у части клиентов
               исход меняется (concept drift: модель устаревает).
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from src.data.validation import (
    PAYMENT_AMOUNT_COLUMNS,
    PAYMENT_COLUMNS,
    TARGET,
    load_and_validate,
)
from src.models.train import load_params
from src.models.train_nn import split_data

SCENARIOS = ("none", "limits", "crisis", "concept")


def holdout_rows(input_path: str) -> pd.DataFrame:
    """Взять исходные строки тестовой части с тем же разбиением, что при обучении."""
    params = load_params()
    _, _, x_test, _, _, _ = split_data(input_path, params)
    data = load_and_validate(input_path)
    return data.loc[x_test.index]


def make_batch(
    data: pd.DataFrame, scenario: str, size: int, seed: int, keep_target: bool
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    batch = data.sample(n=min(size, len(data)), random_state=seed).copy()

    if scenario == "limits":
        batch["LIMIT_BAL"] = (batch["LIMIT_BAL"] * 1.5).round(-3)
    elif scenario == "crisis":
        # У 40% клиентов задержка растет на 1-2 месяца, выплаты падают.
        affected = rng.random(len(batch)) < 0.4
        for column in PAYMENT_COLUMNS:
            delay = rng.integers(1, 3, size=len(batch))
            batch.loc[affected, column] = np.clip(
                batch.loc[affected, column].clip(lower=0) + delay[affected], -2, 8
            )
        for column in PAYMENT_AMOUNT_COLUMNS:
            batch.loc[affected, column] = (batch.loc[affected, column] * 0.5).round()
        # Часть затронутых клиентов в итоге уходит в дефолт.
        new_defaults = affected & (rng.random(len(batch)) < 0.3)
        batch.loc[new_defaults, TARGET] = 1
    elif scenario == "concept":
        # Признаки не меняются, но у 35% клиентов исход случайный:
        # прежние закономерности перестают работать.
        changed = rng.random(len(batch)) < 0.35
        batch.loc[changed, TARGET] = rng.integers(0, 2, size=changed.sum())

    if not keep_target:
        batch = batch.drop(columns=[TARGET])
    return batch


def main() -> None:
    parser = argparse.ArgumentParser(description="Генерация партии заявок.")
    parser.add_argument("--input", default="data/processed/credit_card.csv")
    parser.add_argument("--scenario", choices=SCENARIOS, default="none")
    parser.add_argument("--size", type=int, default=3000)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--no-target", action="store_true")
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    batch = make_batch(
        holdout_rows(args.input),
        args.scenario,
        args.size,
        args.seed,
        not args.no_target,
    )
    output = Path(args.output or f"data/current/batch_{args.scenario}.csv")
    output.parent.mkdir(parents=True, exist_ok=True)
    batch.to_csv(output, index=False)
    print(f"Сохранена партия {output}: {len(batch)} строк, сценарий {args.scenario}")


if __name__ == "__main__":
    main()
