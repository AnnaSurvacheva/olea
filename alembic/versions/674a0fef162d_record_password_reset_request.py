"""Record the latest password-reset request for asynchronous delivery."""

import sqlalchemy as sa

from alembic import op

revision = "674a0fef162d"
down_revision = "21bc2512f4f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_reset_request_id", sa.Uuid()))
    op.add_column(
        "users", sa.Column("password_reset_requested_at", sa.DateTime(timezone=True))
    )


def downgrade() -> None:
    op.drop_column("users", "password_reset_requested_at")
    op.drop_column("users", "password_reset_request_id")
