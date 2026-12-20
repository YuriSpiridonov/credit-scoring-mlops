"""Схема запроса API на Pydantic.

Правила те же, что в Pandera-схеме из src/data/validation.py.
Pandera удобна для проверки обучающей таблицы целиком, но на одной
записи тратит около 20 мс. Pydantic проверяет запись примерно
за 0.05 мс и сам формирует документацию OpenAPI.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from src.data.validation import BILL_COLUMNS, PAYMENT_AMOUNT_COLUMNS, PAYMENT_COLUMNS

fields = {
    "ID": (int | None, Field(default=None, ge=1)),
    "LIMIT_BAL": (float, Field(gt=0)),
    "SEX": (Literal[1, 2], ...),
    "EDUCATION": (int, Field(ge=0, le=6)),
    "MARRIAGE": (int, Field(ge=0, le=3)),
    "AGE": (int, Field(ge=18, le=100)),
}
for column in PAYMENT_COLUMNS:
    fields[column] = (int, Field(ge=-3, le=10))
for column in BILL_COLUMNS:
    fields[column] = (float, Field(ge=-1_000_000, le=2_000_000))
for column in PAYMENT_AMOUNT_COLUMNS:
    fields[column] = (float, Field(ge=0))


class _Base(BaseModel):
    # extra="forbid" повторяет strict=True из Pandera: лишние поля
    # чаще всего означают ошибку в интеграции на стороне клиента.
    model_config = ConfigDict(extra="forbid")


CreditApplication = create_model("CreditApplication", __base__=_Base, **fields)
