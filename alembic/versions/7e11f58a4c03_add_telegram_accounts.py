"""Link verified Telegram identities to existing Olea accounts."""

import sqlalchemy as sa

from alembic import op

revision = "7e11f58a4c03"
down_revision = "4fa92dc15bf8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telegram_accounts",
        sa.Column(
            "telegram_user_id", sa.BigInteger(), primary_key=True, autoincrement=False
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("last_auth_date", sa.BigInteger(), nullable=True),
        sa.UniqueConstraint("user_id", name="uq_telegram_accounts_user_id"),
    )


def downgrade() -> None:
    op.drop_table("telegram_accounts")
