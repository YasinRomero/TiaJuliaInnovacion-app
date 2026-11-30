"""Fixtures de pytest: base de datos de pruebas aislada en PostgreSQL."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

TEST_DB_URL = os.environ.get("TIAJULIA_TEST_DATABASE_URL")
url = make_url(TEST_DB_URL) if TEST_DB_URL else None
if url is not None:
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        raise pytest.UsageError("Se requiere PostgreSQL con psycopg para las pruebas.")

os.environ["DATABASE_URL"] = (
    url.render_as_string(hide_password=False)
    if url is not None else "postgresql+psycopg://pytest:pytest@127.0.0.1:1/pytest"
)
os.environ["APP_ENV"] = "development"
os.environ["SALES_HISTORY_ORIGIN"] = "simulado"


@pytest.fixture(scope="session")
def setup_database():
    if url is None:
        pytest.fail("Configura TIAJULIA_TEST_DATABASE_URL con una base exclusiva de pruebas.", pytrace=False)
    from app.core.database import Base
    from app.infrastructure.db import models

    schema = "pytest_" + uuid4().hex
    engine = create_engine(url, future=True, pool_size=1, max_overflow=0, pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        scoped_engine = engine.execution_options(schema_translate_map={None: schema})
        try:
            Base.metadata.create_all(scoped_engine)
            yield scoped_engine
        finally:
            with engine.begin() as conn:
                conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    finally:
        engine.dispose()


@pytest.fixture
def db_session(setup_database):
    with setup_database.connect() as connection:
        transaction = connection.begin()
        session = sessionmaker(bind=connection, future=True, join_transaction_mode="create_savepoint")()
        try:
            yield session
        finally:
            session.close()
            if transaction.is_active:
                transaction.rollback()


@pytest.fixture(scope="session")
def api_client(setup_database):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.database import engine as app_engine

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app_engine.dispose()


@pytest.fixture
def client(db_session, api_client, monkeypatch):
    from app.core.database import get_db
    from app.main import app
    from app.presentation.api.v1.routers import orders_router

    monkeypatch.setattr(orders_router, "refresh_forecast", lambda origin: None)

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield api_client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def seed_catalog(db_session):
    """Minimal catalog for order flow tests."""
    from decimal import Decimal
    from app.infrastructure.db.models import (
        CategoryModel,
        IngredientModel,
        OptionGroupModel,
        OptionModel,
        PaymentMethodModel,
        ProductModel,
        ProductOptionGroupModel,
        RecipeComponentModel,
        UserModel,
    )

    user = UserModel(name="Olga", is_active=True)
    cash = PaymentMethodModel(name="Efectivo")
    yape = PaymentMethodModel(name="Yape")
    db_session.add_all([user, cash, yape])
    db_session.flush()

    category = CategoryModel(name="Jugos", allows_multiple_ingredients=True)
    db_session.add(category)
    db_session.flush()

    papaya = IngredientModel(
        name="Papaya", category="Fruta", base_unit="kg",
        current_stock=Decimal("10"), min_stock_alert=Decimal("5"),
    )
    agua = IngredientModel(
        name="Agua", category="Abarrote", base_unit="ml",
        current_stock=Decimal("20000"), min_stock_alert=Decimal("5000"),
    )
    db_session.add_all([papaya, agua])
    db_session.flush()

    size_group = OptionGroupModel(name="Tamaño")
    fruit_group = OptionGroupModel(name="Fruta")
    base_group = OptionGroupModel(name="Base")
    db_session.add_all([size_group, fruit_group, base_group])
    db_session.flush()

    grande = OptionModel(group_id=size_group.id, name="Grande", extra_cost=Decimal("2.00"))
    papaya_opt = OptionModel(group_id=fruit_group.id, name="Papaya", extra_cost=Decimal("0"), linked_ingredient_id=papaya.id)
    agua_opt = OptionModel(group_id=base_group.id, name="Agua", extra_cost=Decimal("0"), linked_ingredient_id=agua.id)
    db_session.add_all([grande, papaya_opt, agua_opt])
    db_session.flush()

    product = ProductModel(name="Jugo Especial", category_id=category.id, base_price=Decimal("10.00"))
    db_session.add(product)
    db_session.flush()
    db_session.add_all(
        [
            ProductOptionGroupModel(product_id=product.id, group_id=size_group.id),
            ProductOptionGroupModel(product_id=product.id, group_id=fruit_group.id),
            ProductOptionGroupModel(product_id=product.id, group_id=base_group.id),
            # recipe: 0.20 kg papaya per unit; water fixed 180 ml
            RecipeComponentModel(
                product_id=product.id, option_id=papaya_opt.id, ingredient_id=papaya.id,
                quantity_per_unit=Decimal("0.200"), size_multiplier={"Chico": 0.8, "Mediano": 1.0, "Grande": 1.25},
            ),
            RecipeComponentModel(
                product_id=product.id, option_id=agua_opt.id, ingredient_id=agua.id,
                quantity_per_unit=Decimal("180"),
            ),
        ]
    )
    db_session.flush()

    return {
        "user_id": user.id,
        "cash_id": cash.id,
        "yape_id": yape.id,
        "product_id": product.id,
        "size_grande_id": grande.id,
        "papaya_option_id": papaya_opt.id,
        "agua_option_id": agua_opt.id,
        "papaya_ingredient_id": papaya.id,
        "agua_ingredient_id": agua.id,
    }
