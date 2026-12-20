"""Обучение модели, подбор параметров и логирование в MLflow."""

import argparse
import json
from pathlib import Path

import joblib
import matplotlib.pyplot as plt
import mlflow
import mlflow.sklearn
import pandas as pd
import yaml
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    RocCurveDisplay,
)
from sklearn.model_selection import GridSearchCV, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src.data.validation import load_and_validate
from src.features import make_features


def load_params(path: str = "params.yaml") -> dict[str, float | int]:
    """Загрузить параметры обучения из YAML-файла."""
    with Path(path).open(encoding="utf-8") as file:
        params = yaml.safe_load(file)
    if not isinstance(params, dict):
        raise ValueError("Файл параметров должен содержать объект YAML")
    return params


def build_preprocessor(features: pd.DataFrame) -> ColumnTransformer:
    """Создать преобразование признаков: числа масштабируются, категории кодируются.

    Плотный выход OneHotEncoder нужен нейронной сети, она не принимает
    разреженные матрицы.
    """
    categorical = features.select_dtypes(
        include=["object", "category", "string"]
    ).columns.tolist()
    numeric = [column for column in features.columns if column not in categorical]
    numeric_pipe = Pipeline(
        [("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler())]
    )
    categorical_pipe = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("encoder", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]
    )
    return ColumnTransformer(
        [
            ("numeric", numeric_pipe, numeric),
            ("categorical", categorical_pipe, categorical),
        ]
    )


def build_pipeline(features: pd.DataFrame) -> Pipeline:
    """Создать sklearn Pipeline с логистической регрессией (базовая модель)."""
    return Pipeline(
        [
            ("preprocess", build_preprocessor(features)),
            ("model", LogisticRegression(max_iter=1000, class_weight="balanced")),
        ]
    )


def train(input_path: str, model_path: str, artifact_dir: str) -> dict[str, float]:
    """Обучить пять конфигураций и сохранить лучшую модель."""
    params = load_params()
    data = load_and_validate(input_path)
    features, target = make_features(data)
    x_train, x_test, y_train, y_test = train_test_split(
        features,
        target,
        test_size=params["test_size"],
        random_state=params["random_state"],
        stratify=target,
    )
    mlflow.set_experiment("credit-default")
    candidate_cs = [0.01, 0.1, 1, 10, 100]
    best_estimator = None
    best_metrics: dict[str, float] = {}
    best_probabilities = None
    best_run_id = ""
    for candidate_c in candidate_cs:
        with mlflow.start_run(run_name=f"logistic-regression-C-{candidate_c}") as run:
            search = GridSearchCV(
                build_pipeline(features),
                {"model__C": [candidate_c]},
                cv=int(params["cv"]),
                scoring="roc_auc",
                n_jobs=-1,
            )
            search.fit(x_train, y_train)
            probabilities = search.predict_proba(x_test)[:, 1]
            predictions = (probabilities >= 0.5).astype(int)
            metrics = {
                "roc_auc": roc_auc_score(y_test, probabilities),
                "precision": precision_score(y_test, predictions),
                "recall": recall_score(y_test, predictions),
                "f1": f1_score(y_test, predictions),
            }
            mlflow.log_params(
                {"C": candidate_c, "cv": int(params["cv"]), "threshold": 0.5}
            )
            mlflow.log_metrics(metrics)
            mlflow.sklearn.log_model(
                search.best_estimator_, "model", serialization_format="pickle"
            )
            if not best_metrics or metrics["roc_auc"] > best_metrics["roc_auc"]:
                best_estimator = search.best_estimator_
                best_metrics = metrics
                best_probabilities = probabilities
                best_run_id = run.info.run_id

    Path(artifact_dir).mkdir(parents=True, exist_ok=True)
    plot_path = Path(artifact_dir) / "roc_curve.png"
    RocCurveDisplay.from_predictions(y_test, best_probabilities)
    plt.tight_layout()
    plt.savefig(plot_path)
    plt.close()
    with mlflow.start_run(run_id=best_run_id):
        mlflow.log_artifact(str(plot_path))
    Path(model_path).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(best_estimator, model_path)
    Path("metrics.json").write_text(
        json.dumps(best_metrics, indent=2), encoding="utf-8"
    )
    metric_names = {
        "roc_auc": "ROC-AUC",
        "precision": "Точность",
        "recall": "Полнота",
        "f1": "F1-мера",
    }
    print(
        "Метрики лучшей модели: "
        + ", ".join(
            f"{metric_names[key]} = {round(value, 4)}"
            for key, value in best_metrics.items()
        )
    )
    return best_metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Обучение PD-модели.")
    parser.add_argument("--input", default="data/processed/credit_card.csv")
    parser.add_argument("--model", default="models/credit_default.joblib")
    parser.add_argument("--artifacts", default="artifacts")
    args = parser.parse_args()
    train(args.input, args.model, args.artifacts)
