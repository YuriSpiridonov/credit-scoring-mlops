"""Необязательный кэш предсказаний в Redis.

Клиенты часто повторно запрашивают оценку той же заявки (повторная
отправка формы, проверка в разных системах банка). Кэш снимает эту
нагрузку с модели. Если Redis недоступен, API работает без кэша.
"""

import hashlib
import json
import logging

logger = logging.getLogger("credit_api")


class PredictionCache:
    def __init__(self, redis_url: str, ttl: int, model_version: str):
        self.ttl = ttl
        self.model_version = model_version
        self.client = None
        if not redis_url:
            return
        try:
            import redis

            self.client = redis.Redis.from_url(redis_url, socket_timeout=0.05)
            self.client.ping()
        except Exception as error:  # noqa: BLE001
            logger.warning("Redis недоступен, кэш выключен: %s", error)
            self.client = None

    def key(self, payload: dict) -> str:
        # Версия модели входит в ключ: после выкладки новой модели
        # старые ответы из кэша не используются.
        body = json.dumps(payload, sort_keys=True, default=str)
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        return f"pred:{self.model_version}:{digest}"

    def get(self, payload: dict) -> dict | None:
        if self.client is None:
            return None
        try:
            value = self.client.get(self.key(payload))
        except Exception:  # noqa: BLE001
            return None
        return json.loads(value) if value else None

    def set(self, payload: dict, result: dict) -> None:
        if self.client is None:
            return
        try:
            self.client.setex(self.key(payload), self.ttl, json.dumps(result))
        except Exception:  # noqa: BLE001
            pass
