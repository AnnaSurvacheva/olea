"""Store account language preferences and optional scheduled question translations."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "10e6b60d79bf"
down_revision = "7e11f58a4c03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("locale", sa.String(35), nullable=False, server_default="en"),
    )
    op.add_column(
        "questions",
        sa.Column(
            "translations", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
    )


def downgrade() -> None:
    op.drop_column("questions", "translations")
    op.drop_column("users", "locale")
