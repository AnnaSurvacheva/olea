"""Replace journal text snapshots with entry references."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "395b37ddb3b4"
down_revision = "10e6b60d79bf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("entry_idempotency_keys", sa.Column("entry_id", sa.Integer()))
    op.add_column(
        "entry_idempotency_keys",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.execute(
        """
        UPDATE entry_idempotency_keys AS request
        SET entry_id = entry.id, created_at = entry.created_at
        FROM entries AS entry
        WHERE entry.user_id = request.user_id
          AND entry.id = (request.response->>'id')::integer
        """
    )
    op.create_foreign_key(
        "fk_entry_idempotency_entry",
        "entry_idempotency_keys",
        "entries",
        ["entry_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_entry_idempotency_entry", "entry_idempotency_keys", ["entry_id"]
    )
    op.create_index(
        "ix_entry_idempotency_created", "entry_idempotency_keys", ["created_at"]
    )
    op.drop_column("entry_idempotency_keys", "response")


def downgrade() -> None:
    # Erased snapshots cannot be recovered from a schema downgrade.
    op.add_column("entry_idempotency_keys", sa.Column("response", postgresql.JSONB()))
    op.drop_index("ix_entry_idempotency_created", table_name="entry_idempotency_keys")
    op.drop_index("ix_entry_idempotency_entry", table_name="entry_idempotency_keys")
    op.drop_constraint(
        "fk_entry_idempotency_entry", "entry_idempotency_keys", type_="foreignkey"
    )
    op.drop_column("entry_idempotency_keys", "created_at")
    op.drop_column("entry_idempotency_keys", "entry_id")
