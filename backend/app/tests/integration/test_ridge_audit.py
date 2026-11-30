from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.core.config import settings
from app.core.timezone import now_lima
from app.infrastructure.db.models import AIDailyForecastModel, AIForecastRunModel, OrderModel, OrderDetailModel, ProductModel
from app.infrastructure.ml import ridge_daily
from app.infrastructure.ml.inferencia import ModelUnavailableError


def _history(db, catalog, origin="simulado"):
    product = db.get(ProductModel, catalog["product_id"])
    today = now_lima().date()
    product.created_at = datetime.combine(today - timedelta(days=8), datetime.min.time(), tzinfo=ZoneInfo("America/Lima"))
    for offset in range(7, 0, -1):
        stamp = datetime.combine(today - timedelta(days=offset), datetime.min.time(), tzinfo=ZoneInfo("America/Lima"))
        order = OrderModel(user_id=catalog["user_id"], order_type="mostrador", status="pagado", origin=origin,
                           payment_method_id=catalog["cash_id"], created_at=stamp)
        db.add(order)
        db.flush()
        db.add(OrderDetailModel(order_id=order.id, product_id=product.id, quantity=3, unit_price=Decimal("10"), subtotal=Decimal("30")))
    db.flush()


def test_origin_and_append_only(client, db_session, seed_catalog):
    _history(db_session, seed_catalog)
    simulated = client.post("/api/v1/forecasts/daily/generate?origen=simulado").json()
    assert simulated["status"] == "ok"
    second = client.post("/api/v1/forecasts/daily/generate?origen=simulado").json()
    assert second["run_id"] != simulated["run_id"]
    assert second["items"][0]["id"] != simulated["items"][0]["id"]
    assert second["items"][0]["origen_historial"] == "simulado"
    row = db_session.get(AIDailyForecastModel, second["items"][0]["id"])
    assert row.inference_latency_ms >= 0
    assert len(row.input_history) == 7
    real = client.post("/api/v1/forecasts/daily/generate?origen=real").json()
    assert real["status"] == "insufficient_data"
    assert real["items"] == []
    assert client.get("/api/v1/forecasts/daily?origen=simulado").json()["run_id"] == second["run_id"]
    assert client.post("/api/v1/forecasts/daily/generate?origen=incorrecto").status_code == 422


def test_controlled_failure(client, db_session, seed_catalog, monkeypatch):
    _history(db_session, seed_catalog)
    def fail(_):
        raise ModelUnavailableError("test")
    monkeypatch.setattr(ridge_daily, "predecir", fail)
    response = client.post("/api/v1/forecasts/daily/generate?origen=simulado").json()
    assert response["status"] == "model_unavailable"
    assert response["items"] == []
    assert "manualmente" in response["message"]
    assert db_session.get(AIForecastRunModel, response["run_id"]).status == "model_unavailable"


def test_protected_api(client, monkeypatch):
    monkeypatch.setattr(settings, "api_auth_required", True)
    monkeypatch.setattr(settings, "api_access_token", "a" * 48)
    assert client.get("/api/v1/forecasts/daily").status_code == 401
    assert client.get("/api/v1/forecasts/daily", headers={"Authorization": "Bearer incorrecta"}).status_code == 401
    assert client.get("/api/v1/forecasts/daily", headers={"Authorization": "Bearer " + "a" * 48}).status_code == 200
