from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.core.timezone import now_lima
from app.infrastructure.db.models import AIDailyForecastModel, AIForecastRunModel, OrderModel, OrderDetailModel, ProductModel
from app.infrastructure.ml import ridge_daily
from app.infrastructure.ml.inferencia import ModelUnavailableError


def _history(db, catalog, origin="simulado"):
    product = db.get(ProductModel, catalog["product_id"])
    today = now_lima().date()
    product.created_at = datetime.combine(today - timedelta(days=8), datetime.min.time(), tzinfo=ZoneInfo("America/Lima"))
    orders = [
        OrderModel(
            user_id=catalog["user_id"],
            order_type="mostrador",
            status="pagado",
            origin=origin,
            payment_method_id=catalog["cash_id"],
            total_amount=Decimal("30"),
            created_at=datetime.combine(
                today - timedelta(days=offset),
                datetime.min.time(),
                tzinfo=ZoneInfo("America/Lima"),
            ),
        )
        for offset in range(7, 0, -1)
    ]
    db.add_all(orders)
    db.flush()
    db.add_all([
        OrderDetailModel(
            order_id=order.id,
            product_id=product.id,
            quantity=3,
            unit_price=Decimal("10"),
            subtotal=Decimal("30"),
        )
        for order in orders
    ])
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


def test_quick_access(client):
    response = client.get("/api/v1/forecasts/daily")
    assert response.status_code == 200
    assert client.get("/api/v1/auth/session").status_code == 404
    assert client.get("/api/v1/auth/status").status_code == 404


def test_forecast_cors(client):
    from app.core.config import settings
    origin = settings.cors_origin_list[0]
    response = client.options(
        "/api/v1/forecasts/daily/generate",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
