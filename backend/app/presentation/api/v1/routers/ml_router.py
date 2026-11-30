"""Endpoints de inferencia diaria y detección independiente de anomalías."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.infrastructure.db.repositories import inventory_repo
from app.infrastructure.ml.anomaly_detection import detect_anomalies, persist_anomalies
from app.infrastructure.ml.ridge_daily import forecast_daily, list_daily_forecasts

router = APIRouter()


@router.get("/forecasts/daily")
def get_daily_forecasts(origen: Literal["real", "simulado"] | None = None, db: Session = Depends(get_db)):
    """Return the persisted AI forecast for the current Lima business date."""
    return list_daily_forecasts(db, history_origin=origen)


@router.post("/forecasts/daily/generate")
def generate_daily_forecasts(origen: Literal["real", "simulado"] | None = None, db: Session = Depends(get_db)):
    """Run Ridge inference from the previous seven completed business days."""
    return forecast_daily(db, history_origin=origen)


@router.get("/anomalies")
def list_anomalies(
    from_date: date = Query(alias="from"),
    to_date: date = Query(alias="to"),
    db: Session = Depends(get_db),
):
    anomalies = inventory_repo.list_anomalies(db, from_date, to_date)
    return {
        "items": [
            {
                "id": item.id,
                "detected_date": item.detected_date.isoformat(),
                "anomaly_type": item.anomaly_type,
                "description": item.description,
                "expected_value": float(item.expected_value) if item.expected_value is not None else None,
                "actual_value": float(item.actual_value) if item.actual_value is not None else None,
                "is_reviewed": item.is_reviewed,
            }
            for item in anomalies
        ]
    }


@router.post("/anomalies/detect")
def run_detection(db: Session = Depends(get_db)):
    anomalies = detect_anomalies(db)
    saved = persist_anomalies(db, anomalies)
    return {"detected": len(anomalies), "saved": saved}


@router.patch("/anomalies/{anomaly_id}/reviewed")
def review_anomaly(anomaly_id: int, db: Session = Depends(get_db)):
    anomaly = inventory_repo.get_anomaly(db, anomaly_id)
    if anomaly is None:
        raise NotFoundError("No encontramos esa anomalía.")
    anomaly.is_reviewed = True
    db.commit()
    return {"id": anomaly.id, "is_reviewed": True}
