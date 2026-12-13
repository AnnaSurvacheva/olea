"""Index notification expiration for bounded retention cleanup."""

from alembic import op

revision = "2e53a59b32e0"
down_revision = "284d0c674931"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_notification_events_expires_at", "notification_events", ["expires_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_notification_events_expires_at", table_name="notification_events")
