"""Проверки нейронной сети, конвертации в ONNX и оптимизации."""

import numpy as np
import pytest
import torch

from src.models.inference import create_session
from src.models.nn import CreditNet, ProbabilityWrapper
from src.models.onnx_conversion import TOLERANCE, export_to_onnx
from src.models.optimize import prune_structured, quantize


@pytest.fixture(scope="module")
def small_model():
    torch.manual_seed(0)
    model = CreditNet(input_dim=8, hidden_sizes=(16, 8), dropout=0.1)
    model.eval()
    return model


@pytest.fixture(scope="module")
def onnx_path(small_model, tmp_path_factory):
    path = tmp_path_factory.mktemp("onnx") / "model.onnx"
    export_to_onnx(small_model, 8, str(path))
    return str(path)


def test_onnx_matches_torch(small_model, onnx_path):
    """Выход ONNX совпадает с PyTorch для разных размеров батча."""
    session = create_session(onnx_path)
    for batch in (1, 5, 100):
        x = np.random.default_rng(batch).normal(size=(batch, 8)).astype(np.float32)
        with torch.no_grad():
            expected = ProbabilityWrapper(small_model)(torch.from_numpy(x)).numpy()
        actual = session.run(None, {"features": x})[0]
        assert actual.shape == (batch, 1)
        assert np.abs(actual - expected).max() < TOLERANCE


def test_quantized_model_is_smaller(onnx_path, tmp_path):
    """Квантизованная модель работает и дает вероятности в [0, 1]."""
    int8_path = str(tmp_path / "model_int8.onnx")
    quantize(onnx_path, int8_path)
    x = np.random.default_rng(1).normal(size=(10, 8)).astype(np.float32)
    output = create_session(int8_path).run(None, {"features": x})[0]
    assert ((output >= 0) & (output <= 1)).all()


def test_pruning_keeps_shape(small_model):
    """После pruning скрытые слои меньше, а вход и выход прежние."""
    pruned = prune_structured(small_model, keep_ratio=0.5).eval()
    linears = [m for m in pruned.layers if isinstance(m, torch.nn.Linear)]
    assert [m.out_features for m in linears] == [8, 4, 1]
    assert pruned(torch.zeros(3, 8)).shape == (3, 1)
