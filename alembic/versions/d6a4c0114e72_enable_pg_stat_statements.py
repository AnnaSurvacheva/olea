"""Create the PostgreSQL statement statistics extension in this database."""

from alembic import op

revision = "d6a4c0114e72"
down_revision = "148cc735ceb2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS pg_stat_statements")
