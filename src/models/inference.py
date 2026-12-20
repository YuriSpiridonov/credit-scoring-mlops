"""Инференс ONNX-модели: общий код для API, мониторинга и бенчмарков."""

import joblib
import numpy as np
import onnxruntime as ort
import pandas as pd

from src.features import make_features


def create_session(
    onnx_path: str,
    providers: list[str] | None = None,
    threads: int = 0,
) -> ort.InferenceSession:
    """Создать сессию ONNX Runtime.

    threads=0 оставляет выбор числа потоков ONNX Runtime. В контейнере
    лучше задавать его явно по лимиту CPU, иначе потоки конкурируют.
    """
    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    options.intra_op_num_threads = threads
    return ort.InferenceSession(
        onnx_path, options, providers=providers or ["CPUExecutionProvider"]
    )


class OnnxPredictor:
    """Модель для продакшена: sklearn-препроцессор плюс ONNX-граф сети."""

    def __init__(self, onnx_path: str, preprocessor_path: str, threads: int = 0):
        self.preprocessor = joblib.load(preprocessor_path)
        self.session = create_session(onnx_path, threads=threads)
        self.input_name = self.session.get_inputs()[0].name

    def transform(self, data: pd.DataFrame) -> np.ndarray:
        """Превратить проверенные исходные поля в матрицу для сети."""
        features, _ = make_features(data)
        return self.preprocessor.transform(features).astype(np.float32)

    def predict_matrix(self, matrix: np.ndarray) -> np.ndarray:
        """Вернуть вероятности дефолта для готовой матрицы признаков."""
        output = self.session.run(None, {self.input_name: matrix})[0]
        return output.ravel()

    def predict_proba(self, data: pd.DataFrame) -> np.ndarray:
        """Вернуть вероятности дефолта для таблицы исходных полей."""
        return self.predict_matrix(self.transform(data))
