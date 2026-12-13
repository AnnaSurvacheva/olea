from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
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
    ) -> None:
        await self.session.execute(
            insert(PasswordResetTokenModel)
            .values(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
            .on_conflict_do_nothing(index_elements=[PasswordResetTokenModel.token_hash])
        )

    async def begin_request(
        self, user_id: int, request_id: UUID, now: datetime
    ) -> bool:
        updated = await self.session.scalar(
            update(UsersModel)
            .where(UsersModel.id == user_id)
            .values(
                password_reset_request_id=request_id, password_reset_requested_at=now
            )
            .returning(UsersModel.id)
        )
        return updated is not None

    async def _invalidate(self, user_id: int, now: datetime) -> None:
        await self.session.execute(
            update(PasswordResetTokenModel)
            .where(
                PasswordResetTokenModel.user_id == user_id,
                PasswordResetTokenModel.consumed_at.is_(None),
            )
            .values(consumed_at=now)
        )

    async def get_by_hash(self, token_hash: str) -> PasswordResetToken | None:
        model = await self.session.scalar(
            select(PasswordResetTokenModel).where(
                PasswordResetTokenModel.token_hash == token_hash
            )
        )
        return self._to_entity(model) if model is not None else None

    async def get_by_hash_for_update(
        self,
        token_hash: str,
    ) -> PasswordResetToken | None:
        # Request creation, issuance and confirmation all lock the user first.
        owner = await self.session.scalar(
            select(UsersModel.id)
            .join(
                PasswordResetTokenModel,
                PasswordResetTokenModel.user_id == UsersModel.id,
            )
            .where(PasswordResetTokenModel.token_hash == token_hash)
            .with_for_update(of=UsersModel)
        )
        if owner is None:
            return None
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
            .returning(PasswordResetTokenModel.user_id)
        )
        user_id = await self.session.scalar(statement)
        if user_id is None:
            return False
        await self._invalidate(user_id, now)
        await self.session.execute(
            update(UsersModel)
            .where(UsersModel.id == user_id)
            .values(password_reset_requested_at=None, password_reset_request_id=None)
        )
        return True
