"""Вырезать группы правил из PrometheusRule для локального Prometheus.

В кластере правила задает объект PrometheusRule. Локальный Prometheus
читает обычный файл правил. Скрипт делает второй из первого, чтобы
правила не расходились.

Запуск: python monitoring/local/extract_rules.py
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "k8s" / "monitoring" / "prometheus-rules.yaml"
TARGET = Path(__file__).parent / "rules.yml"

if __name__ == "__main__":
    rule = yaml.safe_load(SOURCE.read_text(encoding="utf-8"))
    groups = {"groups": rule["spec"]["groups"]}
    TARGET.write_text(
        yaml.safe_dump(groups, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    print(f"Правила сохранены в {TARGET}")
