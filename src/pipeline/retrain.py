"""Команды пайплайна переобучения. Airflow запускает их в подах.

Каждая команда печатает итог в JSON и, если задан путь XCOM_PATH,
записывает его туда. KubernetesPodOperator забирает этот файл как
XCom, и следующий шаг DAG принимает по нему решение.

Команды:
  check-drift     - проверить последнюю партию заявок на дрифт;
  count-new-data  - посчитать новые размеченные данные;
  train           - переобучить модель и протестировать кандидата;
  publish         - зарегистрировать кандидата и запросить выкатку.

Локальный запуск без облака:
  python -m src.pipeline.retrain train --storage ./pipeline-storage --local
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

from src.data.validation import load_and_validate
from src.models.inference import OnnxPredictor
from src.monitoring import evidently_drift
from src.monitoring.simulate_batch import holdout_rows
from src.pipeline.checks import evaluate_candidate
from src.pipeline.storage import Storage

MODEL = "models/credit_nn.onnx"
PREPROCESSOR = "models/preprocessor.joblib"
PROCESSED = "data/processed/credit_card.csv"
CHAMPION_DIR = Path("models/champion")
STATE_KEY = "state/processed.json"


def run(*command: str) -> None:
    print("$ " + " ".join(command), flush=True)
    subprocess.run(command, check=True)


def emit(result: dict) -> None:
    """Напечатать итог и сохранить его как XCom для Airflow."""
    text = json.dumps(result, ensure_ascii=False, default=str)
    print(text)
    xcom_path = os.getenv("XCOM_PATH")
    if xcom_path:
        Path(xcom_path).parent.mkdir(parents=True, exist_ok=True)
        Path(xcom_path).write_text(text, encoding="utf-8")


def new_labeled_batches(storage: Storage) -> list[str]:
    processed = set(storage.read_json(STATE_KEY, default={"batches": []})["batches"])
    return [name for name in storage.list("incoming/labeled") if name not in processed]


# ---------- check-drift ----------


def check_drift(args) -> dict:
    storage = Storage(args.storage)
    if not args.local:
        run("dvc", "pull", "prepare", "convert_onnx", "train_nn")
    batches = [("unlabeled", n) for n in storage.list("incoming/unlabeled")]
    batches += [("labeled", n) for n in storage.list("incoming/labeled")]
    if not batches:
        return {"batch": None, "retrain": False, "reason": "нет новых партий"}
    # Берем самую свежую партию по дате в имени файла.
    kind, name = max(batches, key=lambda item: item[1])
    local = storage.download(f"incoming/{kind}/{name}", f"data/current/{name}")

    summary = evidently_drift.run(
        PROCESSED,
        str(local),
        MODEL,
        PREPROCESSOR,
        "reports/drift",
        "metrics_nn.json",
        args.pushgateway or None,
        args.environment,
    )
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for suffix in (".html", ".json"):
        report = Path("reports/drift") / f"{local.stem}{suffix}"
        storage.upload(report, f"drift/{day}/{report.name}")
    return {
        "batch": name,
        "retrain": summary["retrain_recommended"],
        "dataset_drift": summary["dataset_drift"],
        "prediction_psi": summary["prediction_psi"],
        "performance_decay": summary["performance_decay"],
        "report": storage.path(f"drift/{day}/{local.stem}.html"),
    }


# ---------- count-new-data ----------


def count_new_data(args) -> dict:
    storage = Storage(args.storage)
    names = new_labeled_batches(storage)
    rows = 0
    # Файлы нужны только для подсчета строк, поэтому временный каталог.
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            local = storage.download(f"incoming/labeled/{name}", Path(tmp) / name)
            with local.open(encoding="utf-8") as file:
                rows += sum(1 for _ in file) - 1
    return {
        "new_batches": names,
        "new_rows": rows,
        "retrain": rows >= args.min_new_rows,
    }


# ---------- train ----------


def split_holdout(path: Path, share: int = 3) -> pd.DataFrame:
    """Отделить от партии 30% клиентов для проверки кандидата.

    Отложенные строки не попадают в обучение, иначе кандидат
    проверялся бы на данных, которые уже видел. Деление по остатку
    от ID дает один и тот же результат при повторном запуске.
    """
    data = load_and_validate(path)
    is_holdout = data["ID"] % 10 < share
    data[~is_holdout].to_csv(path, index=False)
    return data[is_holdout].reset_index(drop=True)


def train(args) -> dict:
    storage = Storage(args.storage)
    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if not args.local:
        run("dvc", "pull")

    # Текущая модель из продакшена (чемпион) для сравнения с кандидатом.
    CHAMPION_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(MODEL, CHAMPION_DIR / "credit_nn.onnx")
    shutil.copy(PREPROCESSOR, CHAMPION_DIR / "preprocessor.joblib")

    names = new_labeled_batches(storage)
    holdout = None
    for name in names:
        local = storage.download(f"incoming/labeled/{name}", f"data/incoming/{name}")
        if name == names[-1]:
            holdout = split_holdout(local)
    print(f"Новых размеченных партий: {len(names)}")

    # DVC фиксирует новую версию данных и заново выполняет пайплайн.
    run("dvc", "add", "data/incoming")
    run("dvc", "repro")
    if not args.local:
        # Кэш DVC адресуется по содержимому, поэтому отправка даже
        # отклоненного кандидата безопасна и сохраняет его для анализа.
        run("dvc", "push")

    champion = OnnxPredictor(
        str(CHAMPION_DIR / "credit_nn.onnx"), str(CHAMPION_DIR / "preprocessor.joblib")
    )
    candidate = OnnxPredictor(MODEL, PREPROCESSOR)
    # Проверяем на отложенной части свежей партии: она ближе всего
    # к будущему потоку заявок. Без новых данных - на тестовой части.
    if holdout is not None:
        holdout_name = f"{names[-1]} (отложенные 30%)"
    else:
        holdout = holdout_rows(PROCESSED)
        holdout_name = "test split"
    checks = evaluate_candidate(
        champion, candidate, holdout, "reports/onnx_validation.json"
    )
    accepted = all(item["passed"] for item in checks)
    for item in checks:
        status = "пройдена" if item["passed"] else "НЕ пройдена"
        print(f"Проверка {item['name']}: {status} ({item['value']}; {item['rule']})")

    bundle = {
        "dvc.lock": "dvc.lock",
        "incoming.dvc": "data/incoming.dvc",
        "metrics_nn.json": "metrics_nn.json",
        "onnx_validation.json": "reports/onnx_validation.json",
        "optimization.json": "reports/optimization.json",
    }
    for key, local in bundle.items():
        storage.upload(local, f"candidates/{run_id}/{key}")
    result = {
        "run_id": run_id,
        "accepted": accepted,
        "new_batches": names,
        "holdout": holdout_name,
        "checks": checks,
        "metrics": json.loads(Path("metrics_nn.json").read_text()),
    }
    storage.write_json(f"candidates/{run_id}/result.json", result)
    return result


# ---------- publish ----------


def register_in_mlflow(run_id: str, metrics: dict) -> str | None:
    """Зарегистрировать ONNX-модель в MLflow Model Registry, если он настроен."""
    if not os.getenv("MLFLOW_TRACKING_URI"):
        return None
    import mlflow

    mlflow.set_experiment("credit-default")
    with mlflow.start_run(run_name=f"candidate-{run_id}") as mlflow_run:
        mlflow.log_metrics(metrics)
        mlflow.log_artifact(MODEL, "model")
        mlflow.log_artifact(PREPROCESSOR, "model")
        mlflow.set_tag("pipeline_run_id", run_id)
    version = mlflow.register_model(
        f"runs:/{mlflow_run.info.run_id}/model", "credit-scoring-nn"
    )
    # Alias "challenger": кандидат ждет выкатки. После выкатки CI
    # переносит alias "champion" на эту версию.
    mlflow.MlflowClient().set_registered_model_alias(
        "credit-scoring-nn", "challenger", version.version
    )
    return version.version


def publish(args) -> dict:
    storage = Storage(args.storage)
    result = storage.read_json(f"candidates/{args.run_id}/result.json")
    if not result or not result["accepted"]:
        raise SystemExit(f"Кандидат {args.run_id} не найден или не принят")

    mlflow_version = None
    if not args.local:
        storage.download(f"candidates/{args.run_id}/dvc.lock", "dvc.lock")
        storage.download(f"candidates/{args.run_id}/incoming.dvc", "data/incoming.dvc")
        run("dvc", "pull", "convert_onnx", "train_nn")
        mlflow_version = register_in_mlflow(args.run_id, result["metrics"])

    # Новые партии отмечаются обработанными только после принятия
    # кандидата: при отказе они попадут в следующую попытку.
    state = storage.read_json(STATE_KEY, default={"batches": []})
    state["batches"] = sorted(set(state["batches"]) | set(result["new_batches"]))
    storage.write_json(STATE_KEY, state)

    dispatched = False
    token = os.getenv("GITHUB_TOKEN")
    if token and args.github_repo:
        # Workflow model-update.yml создает pull request с новым dvc.lock.
        # Выкатка идет обычным путем через CI после ревью.
        response = requests.post(
            f"https://api.github.com/repos/{args.github_repo}/dispatches",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            json={
                "event_type": "model-candidate",
                "client_payload": {"run_id": args.run_id},
            },
            timeout=30,
        )
        response.raise_for_status()
        dispatched = True
    return {
        "run_id": args.run_id,
        "mlflow_version": mlflow_version,
        "pull_request_requested": dispatched,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Шаги пайплайна переобучения.")
    parser.add_argument(
        "command", choices=["check-drift", "count-new-data", "train", "publish"]
    )
    parser.add_argument("--storage", default=os.getenv("PIPELINE_STORAGE", ""))
    parser.add_argument("--run-id", default="")
    parser.add_argument("--pushgateway", default=os.getenv("PUSHGATEWAY_URL", ""))
    parser.add_argument("--environment", default=os.getenv("ENVIRONMENT", "local"))
    parser.add_argument("--min-new-rows", type=int, default=5000)
    parser.add_argument("--github-repo", default=os.getenv("GITHUB_REPOSITORY", ""))
    parser.add_argument(
        "--local",
        action="store_true",
        help="без dvc pull/push и внешних сервисов, для проверки на своей машине",
    )
    args = parser.parse_args()
    if not args.storage:
        parser.error("укажите --storage или переменную PIPELINE_STORAGE")
    if args.command == "publish" and not args.run_id:
        parser.error("для publish нужен --run-id")

    commands = {
        "check-drift": check_drift,
        "count-new-data": count_new_data,
        "train": train,
        "publish": publish,
    }
    emit(commands[args.command](args))


if __name__ == "__main__":
    sys.exit(main())
