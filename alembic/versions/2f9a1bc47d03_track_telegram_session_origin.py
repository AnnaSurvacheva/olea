"""Keep Telegram replay protection independent of the account link."""

import sqlalchemy as sa

from alembic import op

revision = "2f9a1bc47d03"
down_revision = "2e53a59b32e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "refresh_tokens",
        sa.Column(
            "telegram_session", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )
    op.create_table(
        "telegram_launches",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_telegram_launches_expires_at", "telegram_launches", ["expires_at"]
    )

    # Earlier releases did not record how a session was issued. Invalidate
    # sessions only for accounts that could have used the Telegram login path.
    op.execute(
        """
        UPDATE refresh_tokens
        SET revoked_at = now()
        WHERE revoked_at IS NULL
          AND EXISTS (
              SELECT FROM telegram_accounts WHERE user_id = refresh_tokens.user_id
          )
        """
    )


def downgrade() -> None:
    op.drop_index("ix_telegram_launches_expires_at", table_name="telegram_launches")
    op.drop_table("telegram_launches")
    op.drop_column("refresh_tokens", "telegram_session")
