"""Index pending password reset delivery requests."""

import sqlalchemy as sa

from alembic import op

revision = "284d0c674931"
down_revision = "395b37ddb3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_users_pending_password_reset",
        "users",
        ["password_reset_requested_at", "id"],
        postgresql_where=sa.text("password_reset_request_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_users_pending_password_reset", table_name="users")
