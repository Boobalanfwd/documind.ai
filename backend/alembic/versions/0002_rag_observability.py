"""Store aggregate RAG token, cost and stage timing measurements."""

from alembic import op

revision = "0002_rag_observability"
down_revision = "0001_production_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in (
        "ALTER TABLE usage_logs ADD COLUMN IF NOT EXISTS embedding_tokens INTEGER",
        "ALTER TABLE usage_logs ADD COLUMN IF NOT EXISTS estimated_cost_usd DOUBLE PRECISION",
        "ALTER TABLE usage_logs ADD COLUMN IF NOT EXISTS retrieval_ms DOUBLE PRECISION",
        "ALTER TABLE usage_logs ADD COLUMN IF NOT EXISTS reranking_ms DOUBLE PRECISION",
        "ALTER TABLE usage_logs ADD COLUMN IF NOT EXISTS generation_ms DOUBLE PRECISION",
        "ALTER TABLE usage_logs ADD COLUMN IF NOT EXISTS validation_ms DOUBLE PRECISION",
    ):
        op.execute(statement)


def downgrade() -> None:
    raise RuntimeError("Observability data migration is intentionally irreversible.")
