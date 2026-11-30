from datetime import datetime, time, timedelta
import logging
from time import perf_counter
import unicodedata

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.timezone import now_lima
from app.infrastructure.db.models import AIDailyForecastModel, AIForecastRunModel, CategoryModel, OrderDetailModel, OrderModel, ProductModel
from app.infrastructure.ml.inferencia import CONTRACT, ModelUnavailableError, predecir

logger = logging.getLogger("tia_julia.ml")


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).split())


CATALOG = {(_normalize(item["producto"]), _normalize(item["categoria"])): item["producto_id"] for item in CONTRACT["catalogo"]}


def _base(target, origin):
    return {
        "status": "insufficient_data", "fecha_objetivo": target.isoformat(),
        "origen_historial": origin, "modelo_version": CONTRACT["modelo"]["version"],
        "items": [], "omitted": [],
        "message": "Se requieren siete días completos con ventas del mismo origen. Los días sin registros no se imputan.",
    }


def list_daily_forecasts(db: Session, target_day=None, history_origin=None) -> dict:
    target = target_day or now_lima().date()
    origin = history_origin or settings.sales_history_origin
    run = db.scalars(select(AIForecastRunModel)
                     .where(AIForecastRunModel.forecast_date == target, AIForecastRunModel.history_origin == origin)
                     .order_by(AIForecastRunModel.id.desc()).limit(1)).first()
    if run is not None:
        return run.response
    response = _base(target, origin)
    response["message"] = "Todavía no se ha generado una predicción para esta fecha y origen."
    return response


def _finish(db, target, origin, response, started):
    latency = round((perf_counter() - started) * 1000, 3)
    response["latencia_ms"] = latency
    run = AIForecastRunModel(forecast_date=target, history_origin=origin, status=response["status"], latency_ms=latency, response={})
    db.add(run)
    db.flush()
    response["run_id"] = run.id
    run.response = dict(response)
    db.commit()
    logger.info("ridge_daily run_id=%s target=%s origin=%s status=%s latency_ms=%s", run.id, target, origin, response["status"], latency)
    return response


def forecast_daily(db: Session, target_day=None, history_origin=None) -> dict:
    started = perf_counter()
    now = now_lima()
    target = target_day or now.date()
    origin = history_origin or settings.sales_history_origin
    days = [target - timedelta(days=offset) for offset in range(7, 0, -1)]
    start = datetime.combine(days[0], time.min, tzinfo=now.tzinfo)
    end = datetime.combine(target, time.min, tzinfo=now.tzinfo)
    local_day = func.date(func.timezone("America/Lima", OrderModel.created_at))
    filters = (OrderModel.status == "pagado", OrderModel.origin == origin, OrderModel.created_at >= start, OrderModel.created_at < end)
    recorded = set(db.scalars(select(local_day).where(*filters).distinct()).all())
    response = _base(target, origin)
    response["dias_registrados"] = len(recorded)
    if not set(days).issubset(recorded):
        return _finish(db, target, origin, response, started)

    products = db.execute(select(ProductModel.id, ProductModel.name, CategoryModel.name, ProductModel.created_at)
                          .outerjoin(CategoryModel, CategoryModel.id == ProductModel.category_id)
                          .where(ProductModel.is_active.is_(True)).order_by(ProductModel.id)).all()
    sales = db.execute(select(OrderDetailModel.product_id, local_day, func.sum(OrderDetailModel.quantity))
                       .join(OrderModel, OrderDetailModel.order_id == OrderModel.id)
                       .where(*filters).group_by(OrderDetailModel.product_id, local_day)).all()
    quantities = {(pid, day): qty for pid, day, qty in sales}
    mapped = [(pid, name, CATALOG.get((_normalize(name), _normalize(cat or ""))), created) for pid, name, cat, created in products]
    for pid, name, sku, created in mapped:
        if sku is None or sum(candidate[2] == sku for candidate in mapped) > 1:
            response["omitted"].append({"product_name": name, "reason": "SKU no admitido o duplicado"})
            continue
        if origin == "real" and created and created > start:
            response["omitted"].append({"product_name": name, "reason": "Producto sin siete días completos en el catálogo"})
            continue
        daily = [quantities.get((pid, day), 0) for day in days]
        if any(int(qty) != qty for qty in daily):
            response["omitted"].append({"product_name": name, "reason": "Cantidad diaria no entera"})
            continue
        history = [{"fecha": day.isoformat(), "cantidad": int(qty)} for day, qty in zip(days, daily)]
        tick = perf_counter()
        try:
            prediction = predecir({"producto_id": sku, "fecha_objetivo": target.isoformat(), "origen_historial": origin, "historial_7d": history})
        except ValueError as exc:
            response["omitted"].append({"product_name": name, "reason": str(exc)})
            continue
        except ModelUnavailableError:
            logger.exception("ridge_daily model_unavailable target=%s origin=%s", target, origin)
            db.rollback()
            response["items"] = []
            response["status"] = "model_unavailable"
            response["message"] = "La IA no está disponible. Revisar manualmente las ventas y el inventario. No se generaron compras automáticas."
            return _finish(db, target, origin, response, started)
        latency = round((perf_counter() - tick) * 1000, 3)
        row = AIDailyForecastModel(forecast_date=target, product_id=pid, sku=sku,
            predicted_quantity=prediction["cantidad_prevista"], units_to_review=prediction["unidades_a_revisar"],
            probability=None, model_version=prediction["modelo_version"], training_origin=prediction["origen_entrenamiento"],
            history_origin=origin, result_type=prediction["tipo_resultado"], input_features=prediction["entrada_features"],
            input_history=history, inference_latency_ms=latency, warning=prediction["advertencia"])
        db.add(row)
        db.flush()
        response["items"].append({**prediction, "id": row.id, "product_id": pid, "product_name": name, "latencia_ms": latency, "historial_7d": history})
        logger.info("ridge_daily inference id=%s sku=%s target=%s origin=%s latency_ms=%s", row.id, sku, target, origin, latency)
    if response["items"]:
        response["status"] = "ok"
        response["message"] = "Predicción calculada con historial " + origin + ". Modelo entrenado con datos simulados. Revisar inventario manualmente."
    else:
        response["message"] = "No hay productos compatibles con historial válido. Realizar revisión manual."
    return _finish(db, target, origin, response, started)
