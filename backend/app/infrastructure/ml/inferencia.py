"""Inferencia Ridge diaria con artefacto inmutable y verificación SHA-256."""

from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
import hashlib
import io
import json
import math
import numbers

import joblib
import pandas as pd

BASE = Path(__file__).resolve().parent / "artifacts"
CONTRACT = json.loads((BASE / "contrato_modelo.json").read_text(encoding="utf-8"))
CATS = {item["producto_id"]: item["categoria"] for item in CONTRACT["catalogo"]}
FEATURES = CONTRACT["modelo"]["features"]


class ModelUnavailableError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def load_artifact():
    metadata = json.loads((BASE / "metadata_modelo.json").read_text(encoding="utf-8"))
    raw = (BASE / "modelo_tia_julia_final.joblib").read_bytes()
    actual_sha = hashlib.sha256(raw).hexdigest()
    expected_sha = CONTRACT["modelo"]["sha256"]
    if actual_sha != metadata["sha256"] or actual_sha != expected_sha:
        raise RuntimeError("Integridad del modelo inválida: SHA-256 no coincide")
    return joblib.load(io.BytesIO(raw)), metadata


def predecir(entrada: dict) -> dict:
    """Devuelve una estimación de ventas para un SKU y una fecha, no una compra."""
    try:
        sku = entrada["producto_id"]
        target = date.fromisoformat(entrada["fecha_objetivo"])
        history = entrada["historial_7d"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Entrada incompleta o fecha objetivo inválida") from exc

    if not isinstance(sku, str) or sku not in CATS:
        raise ValueError("Producto no admitido por el modelo")
    if not isinstance(history, list) or len(history) != 7:
        raise ValueError("Se requieren siete días completos anteriores a la fecha objetivo")

    expected_dates = [(target - timedelta(days=offset)).isoformat() for offset in range(7, 0, -1)]
    if any(not isinstance(item, dict) for item in history) or [item.get("fecha") for item in history] != expected_dates:
        raise ValueError("Historial debe ser consecutivo, ordenado y previo al pronóstico")
    if entrada.get("origen_historial") not in ("real", "simulado"):
        raise ValueError("Indicar origen del historial")

    quantities = [item.get("cantidad") for item in history]
    if any(
        isinstance(value, bool)
        or not isinstance(value, numbers.Integral)
        or not 0 <= value <= 1000
        for value in quantities
    ):
        raise ValueError("Cantidad entera fuera del rango técnico 0–1000")

    features = {
        "producto_id": sku,
        "categoria": CATS[sku],
        "dia_semana": target.weekday(),
        "mes": target.month,
        "fin_semana": int(target.weekday() in (4, 5, 6)),
        "temporada_verano": int(target.month in (12, 1, 2, 3)),
        "lag_1": quantities[-1],
        "lag_7": quantities[0],
        "promedio_7d": sum(quantities) / 7,
    }
    try:
        model, metadata = load_artifact()
        predicted = float(model.predict(pd.DataFrame([features], columns=FEATURES))[0])
        if not math.isfinite(predicted) or predicted > 1000:
            raise RuntimeError("Predicción fuera de rango técnico")
        version = metadata["version"]
    except Exception as exc:
        raise ModelUnavailableError("Modelo no disponible; realizar revisión manual") from exc
    predicted = max(0.0, predicted)

    return {
        "producto_id": sku,
        "fecha_objetivo": target.isoformat(),
        "cantidad_prevista": round(predicted, 2),
        "unidades_a_revisar": round(predicted),
        "probabilidad": None,
        "tipo_resultado": "estimacion_no_vinculante",
        "origen_entrenamiento": "simulado",
        "origen_historial": entrada["origen_historial"],
        "modelo_version": version,
        "entrada_features": features,
        "advertencia": (
            "Pronóstico de ventas observables, no compra automática; revisar inventario. "
            "Regresión sin probabilidad calibrada y entrenada con datos simulados."
        ),
    }
