"""Доступ к общему хранилищу пайплайна через fsspec.

Задачи Airflow выполняются в разных подах и обмениваются файлами через
бакет Object Storage. Для локальной проверки то же хранилище может быть
обычным каталогом: fsspec дает один интерфейс для s3:// и для путей.

Структура хранилища:
  incoming/unlabeled/*.csv  - новые заявки без исходов (для дрифта);
  incoming/labeled/*.csv    - партии с известными исходами (для обучения);
  state/processed.json      - партии, которые уже вошли в обучение;
  drift/<дата>/             - отчеты Evidently;
  candidates/<run_id>/      - файлы модели-кандидата.
"""

import json
import os
from pathlib import Path

import fsspec


class Storage:
    def __init__(self, url: str):
        protocol = url.split("://", 1)[0] if "://" in url else "file"
        options = {}
        if protocol == "s3":
            options["endpoint_url"] = os.getenv(
                "S3_ENDPOINT_URL", "https://storage.yandexcloud.net"
            )
        self.fs = fsspec.filesystem(protocol, **options)
        self.root = url.split("://", 1)[1] if protocol == "s3" else str(Path(url))
        self.protocol = protocol

    def path(self, key: str) -> str:
        return f"{self.root}/{key}"

    def list(self, prefix: str, suffix: str = ".csv") -> list[str]:
        """Вернуть имена файлов под префиксом, отсортированные по имени.

        Имена партий начинаются с даты (2026-12-01_...), поэтому порядок
        по имени совпадает с порядком поступления.
        """
        directory = self.path(prefix)
        if not self.fs.exists(directory):
            return []
        names = [Path(p).name for p in self.fs.ls(directory, detail=False)]
        return sorted(name for name in names if name.endswith(suffix))

    def download(self, key: str, local_path: str | Path) -> Path:
        local_path = Path(local_path)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        self.fs.get(self.path(key), str(local_path))
        return local_path

    def upload(self, local_path: str | Path, key: str) -> None:
        if self.protocol == "file":
            Path(self.path(key)).parent.mkdir(parents=True, exist_ok=True)
        self.fs.put(str(local_path), self.path(key))

    def read_json(self, key: str, default=None):
        if not self.fs.exists(self.path(key)):
            return default
        with self.fs.open(self.path(key), "r", encoding="utf-8") as file:
            return json.load(file)

    def write_json(self, key: str, data) -> None:
        if self.protocol == "file":
            Path(self.path(key)).parent.mkdir(parents=True, exist_ok=True)
        with self.fs.open(self.path(key), "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, ensure_ascii=False)
