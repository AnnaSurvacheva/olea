from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth.domain.entities.password_reset_token import PasswordResetToken
from auth.domain.repositories import PasswordResetTokenRepository
from auth.infrastructure.models import PasswordResetTokenModel
from users.infrastructure.models import UsersModel


class SqlAlchemyPasswordResetTokenRepository(PasswordResetTokenRepository):
    """Persists password-reset token digests and their consumption state."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _to_entity(model: PasswordResetTokenModel) -> PasswordResetToken:
        return PasswordResetToken(
            id=model.id,
            user_id=model.user_id,
            token_hash=model.token_hash,
            expires_at=model.expires_at,
            consumed_at=model.consumed_at,
        )

    async def create(
        self,
        user_id: int,
        token_hash: str,
        expires_at: datetime,
        now: datetime,
    ) -> None:
        # Serialize simultaneous requests for one account before invalidating
        # earlier links, including the first request when there are no tokens.
        await self.session.scalar(
            select(UsersModel.id).where(UsersModel.id == user_id).with_for_update()
        )
        await self.session.execute(
            update(PasswordResetTokenModel)
            .where(
                PasswordResetTokenModel.user_id == user_id,
                PasswordResetTokenModel.consumed_at.is_(None),
            )
            .values(consumed_at=now)
        )
        self.session.add(
            PasswordResetTokenModel(
                user_id=user_id,
                token_hash=token_hash,
                expires_at=expires_at,
            )
        )
        await self.session.flush()

    async def get_by_hash_for_update(
        self,
        token_hash: str,
    ) -> PasswordResetToken | None:
        statement = (
            select(PasswordResetTokenModel)
            .where(PasswordResetTokenModel.token_hash == token_hash)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        model = await self.session.scalar(statement)
        return self._to_entity(model) if model is not None else None

    async def consume(self, token_hash: str, now: datetime) -> bool:
        statement = (
            update(PasswordResetTokenModel)
            .where(
                PasswordResetTokenModel.token_hash == token_hash,
                PasswordResetTokenModel.consumed_at.is_(None),
                PasswordResetTokenModel.expires_at > now,
            )
            .values(consumed_at=func.coalesce(PasswordResetTokenModel.consumed_at, now))
            .returning(PasswordResetTokenModel.id)
        )
        return (await self.session.scalar(statement)) is not None
