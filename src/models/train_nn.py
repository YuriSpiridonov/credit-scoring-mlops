"""Обучение нейронной сети на тех же данных, что и базовая модель."""

import argparse
import json
from pathlib import Path

import joblib
import mlflow
import numpy as np
import torch
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import train_test_split
from torch import nn

from src.data.validation import load_and_validate
from src.features import make_features
from src.models.nn import CreditNet
from src.models.train import build_preprocessor, load_params


def split_data(input_path: str, params: dict):
    """Разделить данные на train, validation и test.

    Test получается тем же разбиением, что и у логистической регрессии,
    поэтому метрики двух моделей можно сравнивать напрямую.
    """
    data = load_and_validate(input_path)
    features, target = make_features(data)
    x_train, x_test, y_train, y_test = train_test_split(
        features,
        target,
        test_size=params["test_size"],
        random_state=params["random_state"],
        stratify=target,
    )
    x_train, x_val, y_train, y_val = train_test_split(
        x_train,
        y_train,
        test_size=params["nn"]["val_size"],
        random_state=params["random_state"],
        stratify=y_train,
    )
    return x_train, x_val, x_test, y_train, y_val, y_test


def predict_proba(model: CreditNet, x: np.ndarray) -> np.ndarray:
    """Посчитать вероятности дефолта для матрицы признаков."""
    model.eval()
    with torch.no_grad():
        logits = model(torch.from_numpy(x.astype(np.float32)))
    return torch.sigmoid(logits).numpy().ravel()


def classification_metrics(y_true, probabilities, threshold: float = 0.5) -> dict:
    """Посчитать метрики в том же составе, что у базовой модели."""
    predictions = (probabilities >= threshold).astype(int)
    return {
        "roc_auc": float(roc_auc_score(y_true, probabilities)),
        "precision": float(precision_score(y_true, predictions)),
        "recall": float(recall_score(y_true, predictions)),
        "f1": float(f1_score(y_true, predictions)),
    }


def train_nn(
    input_path: str,
    model_path: str,
    preprocessor_path: str,
    metrics_path: str,
) -> dict:
    """Обучить сеть с ранней остановкой и сохранить лучшие веса."""
    params = load_params()
    nn_params = params["nn"]
    torch.manual_seed(params["random_state"])
    np.random.seed(params["random_state"])

    x_train, x_val, x_test, y_train, y_val, y_test = split_data(input_path, params)
    preprocessor = build_preprocessor(x_train)
    train_matrix = preprocessor.fit_transform(x_train).astype(np.float32)
    val_matrix = preprocessor.transform(x_val).astype(np.float32)
    test_matrix = preprocessor.transform(x_test).astype(np.float32)

    model = CreditNet(
        train_matrix.shape[1], tuple(nn_params["hidden_sizes"]), nn_params["dropout"]
    )
    # Классы несбалансированы (примерно 22% дефолтов). Вес положительного
    # класса играет ту же роль, что class_weight="balanced" у регрессии.
    positive_weight = (y_train == 0).sum() / (y_train == 1).sum()
    loss_fn = nn.BCEWithLogitsLoss(
        pos_weight=torch.tensor([positive_weight], dtype=torch.float32)
    )
    optimizer = torch.optim.Adam(model.parameters(), lr=nn_params["learning_rate"])
    dataset = torch.utils.data.TensorDataset(
        torch.from_numpy(train_matrix),
        torch.from_numpy(y_train.to_numpy(dtype=np.float32)).unsqueeze(1),
    )
    loader = torch.utils.data.DataLoader(
        dataset, batch_size=nn_params["batch_size"], shuffle=True
    )

    best_auc, best_state, epochs_without_gain = 0.0, None, 0
    mlflow.set_experiment("credit-default")
    with mlflow.start_run(run_name="credit-nn"):
        mlflow.log_params({f"nn_{key}": value for key, value in nn_params.items()})
        for epoch in range(nn_params["max_epochs"]):
            model.train()
            for batch_x, batch_y in loader:
                optimizer.zero_grad()
                loss = loss_fn(model(batch_x), batch_y)
                loss.backward()
                optimizer.step()
            val_auc = roc_auc_score(y_val, predict_proba(model, val_matrix))
            mlflow.log_metric("val_roc_auc", val_auc, step=epoch)
            print(f"Эпоха {epoch + 1}: ROC-AUC на валидации = {val_auc:.4f}")
            if val_auc > best_auc:
                best_auc, epochs_without_gain = val_auc, 0
                best_state = {k: v.clone() for k, v in model.state_dict().items()}
            else:
                epochs_without_gain += 1
                if epochs_without_gain >= nn_params["patience"]:
                    print("Ранняя остановка: качество на валидации не растет")
                    break

        model.load_state_dict(best_state)
        metrics = classification_metrics(y_test, predict_proba(model, test_matrix))
        mlflow.log_metrics(metrics)

    Path(model_path).parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "input_dim": train_matrix.shape[1],
            "hidden_sizes": list(nn_params["hidden_sizes"]),
            "dropout": nn_params["dropout"],
        },
        model_path,
    )
    joblib.dump(preprocessor, preprocessor_path)
    Path(metrics_path).write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print("Метрики сети на test: " + json.dumps(metrics))
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Обучение нейронной сети.")
    parser.add_argument("--input", default="data/processed/credit_card.csv")
    parser.add_argument("--model", default="models/credit_nn.pt")
    parser.add_argument("--preprocessor", default="models/preprocessor.joblib")
    parser.add_argument("--metrics", default="metrics_nn.json")
    args = parser.parse_args()
    train_nn(args.input, args.model, args.preprocessor, args.metrics)
