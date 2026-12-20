"""Smoke-тест развернутого API: готовность, предсказание, проверка входа."""

import argparse
import sys
import time

import requests

EXAMPLE = {
    "LIMIT_BAL": 20000,
    "SEX": 2,
    "EDUCATION": 2,
    "MARRIAGE": 1,
    "AGE": 24,
    "PAY_0": 2,
    "PAY_2": 2,
    "PAY_3": -1,
    "PAY_4": -1,
    "PAY_5": -2,
    "PAY_6": -2,
    "BILL_AMT1": 3913,
    "BILL_AMT2": 3102,
    "BILL_AMT3": 689,
    "BILL_AMT4": 0,
    "BILL_AMT5": 0,
    "BILL_AMT6": 0,
    "PAY_AMT1": 0,
    "PAY_AMT2": 689,
    "PAY_AMT3": 0,
    "PAY_AMT4": 0,
    "PAY_AMT5": 0,
    "PAY_AMT6": 0,
}


def wait_ready(session, base_url: str, attempts: int = 30) -> None:
    for _ in range(attempts):
        try:
            if session.get(f"{base_url}/ready", timeout=5).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(5)
    raise RuntimeError("API не стало готовым")


def run(base_url: str, headers: dict) -> list[str]:
    """Выполнить проверки и вернуть список ошибок."""
    session = requests.Session()
    session.headers.update(headers)
    wait_ready(session, base_url)
    errors = []

    response = session.post(f"{base_url}/predict", json=EXAMPLE, timeout=10)
    body = response.json() if response.ok else {}
    if response.status_code != 200 or not 0 <= body.get("probability", -1) <= 1:
        errors.append(f"/predict: {response.status_code} {response.text[:200]}")

    response = session.post(f"{base_url}/predict/batch", json=[EXAMPLE] * 3, timeout=10)
    if response.status_code != 200 or len(response.json()) != 3:
        errors.append(f"/predict/batch: {response.status_code}")

    bad = dict(EXAMPLE, AGE=5)
    response = session.post(f"{base_url}/predict", json=bad, timeout=10)
    if response.status_code != 422:
        errors.append(f"неверный вход вернул {response.status_code}, ожидался 422")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-тест API.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--header", action="append", default=[])
    args = parser.parse_args()
    headers = dict(item.split("=", 1) for item in args.header)
    errors = run(args.base_url.rstrip("/"), headers)
    for error in errors:
        print(f"Ошибка: {error}")
    print("Smoke-тест пройден" if not errors else "Smoke-тест не пройден")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
