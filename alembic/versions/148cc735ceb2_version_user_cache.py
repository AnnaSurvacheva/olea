"""Store cache revisions alongside authoritative account data."""

import sqlalchemy as sa

from alembic import op

revision = "148cc735ceb2"
down_revision = "735cd94fc810"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name in ("profile_cache_version", "mood_cache_version"):
        op.add_column(
            "users",
            sa.Column(
                name,
                sa.Uuid(),
                server_default=sa.text("gen_random_uuid()"),
                nullable=False,
            ),
        )
    op.create_index("ix_mood_logs_user_day", "mood_logs", ["user_id", "day"])


def downgrade() -> None:
    op.drop_index("ix_mood_logs_user_day", table_name="mood_logs")
    op.drop_column("users", "mood_cache_version")
    op.drop_column("users", "profile_cache_version")
