"""Архитектура нейронной сети для оценки вероятности дефолта."""

import torch
from torch import nn


class CreditNet(nn.Module):
    """Полносвязная сеть (MLP) для табличных данных.

    Для 31 признака глубокая сеть не нужна: две скрытые линейные
    ступени с BatchNorm и Dropout уже дают качество на уровне
    логистической регрессии и хорошо переносятся в ONNX.
    """

    def __init__(
        self,
        input_dim: int,
        hidden_sizes: tuple[int, ...] = (128, 64),
        dropout: float = 0.2,
    ):
        super().__init__()
        layers: list[nn.Module] = []
        previous = input_dim
        for size in hidden_sizes:
            layers += [
                nn.Linear(previous, size),
                nn.BatchNorm1d(size),
                nn.ReLU(),
                nn.Dropout(dropout),
            ]
            previous = size
        layers.append(nn.Linear(previous, 1))
        self.layers = nn.Sequential(*layers)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Вернуть логит дефолта формы (batch, 1)."""
        return self.layers(x)


class ProbabilityWrapper(nn.Module):
    """Обертка для экспорта: добавляет сигмоиду к выходу сети.

    При обучении сигмоида не нужна, потому что BCEWithLogitsLoss
    считает ее сам. В продакшене API ожидает сразу вероятность.
    """

    def __init__(self, model: CreditNet):
        super().__init__()
        self.model = model

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return torch.sigmoid(self.model(x))


def load_checkpoint(path: str) -> CreditNet:
    """Загрузить веса сети из файла .pt и перевести ее в режим инференса."""
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    model = CreditNet(
        checkpoint["input_dim"],
        tuple(checkpoint["hidden_sizes"]),
        checkpoint["dropout"],
    )
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    return model
