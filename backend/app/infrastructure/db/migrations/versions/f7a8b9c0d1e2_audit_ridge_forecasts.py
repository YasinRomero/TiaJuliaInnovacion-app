from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f7a8b9c0d1e2"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("orders", sa.Column("origin", sa.String(20), nullable=False, server_default="simulado"))
    op.create_check_constraint("ck_orders_origin", "orders", "origin IN ('real', 'simulado')")
    op.execute("UPDATE ai_daily_forecasts SET history_origin = 'simulado'")
    op.drop_constraint("uq_ai_daily_forecast_date_product", "ai_daily_forecasts", type_="unique")
    op.add_column("ai_daily_forecasts", sa.Column("input_history", postgresql.JSONB(), nullable=True))
    op.add_column("ai_daily_forecasts", sa.Column("inference_latency_ms", sa.Numeric(12, 3), nullable=True))
    op.create_table(
        "ai_forecast_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("forecast_date", sa.Date(), nullable=False),
        sa.Column("history_origin", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("latency_ms", sa.Numeric(12, 3), nullable=False),
        sa.Column("response", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("idx_ai_forecast_runs_date_origin", "ai_forecast_runs", ["forecast_date", "history_origin"])


def downgrade():
    raise RuntimeError("Restaurar copia de seguridad para preservar el historial de auditoría")
