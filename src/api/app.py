"""Простой FastAPI endpoint для предсказания дефолта."""

import os

import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException

from src.data.validation import validate_features
from src.features import make_features

MODEL_PATH = os.getenv("MODEL_PATH", "models/credit_default.joblib")
app = FastAPI(title="Credit default model")


@app.post("/predict")
def predict(payload: dict) -> dict:
    """Вернуть класс и вероятность дефолта."""
    try:
        row = validate_features(pd.DataFrame([payload]))
        features, _ = make_features(row)
        model = joblib.load(MODEL_PATH)
        probability = float(model.predict_proba(features)[0, 1])
        return {"prediction": int(probability >= 0.5), "probability": probability}
    except (ValueError, KeyError, FileNotFoundError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
