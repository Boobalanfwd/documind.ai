"""Install the document base and production workspace schema."""

from pathlib import Path

from alembic import op

revision = "0001_production_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql_dir = Path(__file__).resolve().parents[2] / "documind" / "infrastructure" / "migrations"
    for name in ("0001_documents.sql", "0002_workspaces.sql", "0003_phase8.sql"):
        for statement in (sql_dir / name).read_text().split(";"):
            if statement.strip():
                op.execute(statement)


def downgrade() -> None:
    raise RuntimeError("The production schema migration is irreversible; use a restore plan.")
