"""Add journal full-text search and tune mood and refresh indexes."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TSVECTOR

from alembic import op

revision = "21bc2512f4f3"
down_revision = "d6a4c0114e72"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "entries",
        sa.Column(
            "search_vector",
            TSVECTOR,
            sa.Computed(
                "to_tsvector('pg_catalog.simple'::regconfig, text)", persisted=True
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_entries_search_vector", "entries", ["search_vector"], postgresql_using="gin"
    )
    # Existing (user_id, created_at, id) indexes already serve DESC via backward scans.
    op.drop_index("ix_mood_logs_user_day", table_name="mood_logs")
    op.create_index(
        "ix_mood_logs_user_day",
        "mood_logs",
        ["user_id", "day"],
        postgresql_include=["score"],
    )
    op.create_index(
        "ix_refresh_tokens_active_family",
        "refresh_tokens",
        ["family_id"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.drop_index("ix_refresh_tokens_family_id", table_name="refresh_tokens")


def downgrade() -> None:
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])
    op.drop_index("ix_refresh_tokens_active_family", table_name="refresh_tokens")
    op.drop_index("ix_mood_logs_user_day", table_name="mood_logs")
    op.create_index("ix_mood_logs_user_day", "mood_logs", ["user_id", "day"])
    op.drop_index("ix_entries_search_vector", table_name="entries")
    op.drop_column("entries", "search_vector")
