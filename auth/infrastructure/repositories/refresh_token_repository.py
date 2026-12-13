from datetime import datetime

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth.domain.entities.refresh_token import RefreshToken
from auth.domain.repositories import RefreshTokenRepository
from auth.infrastructure.models import RefreshTokenModel
from users.infrastructure.models import UsersModel


class SqlAlchemyRefreshTokenRepository(RefreshTokenRepository):
    """Persists refresh-token hashes in PostgreSQL."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _to_entity(model: RefreshTokenModel) -> RefreshToken:
        return RefreshToken(
            id=model.id,
            user_id=model.user_id,
            token_hash=model.token_hash,
            family_id=model.family_id,
            jti=model.jti,
            expires_at=model.expires_at,
            revoked_at=model.revoked_at,
            replaced_by=model.replaced_by,
            created_at=model.created_at,
            telegram_session=model.telegram_session,
        )

    async def create(
        self,
        user_id: int,
        token_hash: str,
        family_id: str,
        jti: str,
        expires_at: datetime,
        *,
        telegram_session: bool = False,
    ) -> RefreshToken:
        model = RefreshTokenModel(
            user_id=user_id,
            token_hash=token_hash,
            family_id=family_id,
            jti=jti,
            expires_at=expires_at,
            telegram_session=telegram_session,
        )
        self.session.add(model)
        await self.session.flush()
        return self._to_entity(model)

    async def get_by_hash_for_update(self, token_hash: str) -> RefreshToken | None:
        """Serialize family changes with password resets and other sessions."""
        owner = await self.session.scalar(
            select(UsersModel.id)
            .join(RefreshTokenModel, RefreshTokenModel.user_id == UsersModel.id)
            .where(RefreshTokenModel.token_hash == token_hash)
            .with_for_update(of=UsersModel, key_share=True)
        )
        if owner is None:
            return None

        statement = (
            select(RefreshTokenModel)
            .where(RefreshTokenModel.token_hash == token_hash)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        model = await self.session.scalar(statement)
        return self._to_entity(model) if model is not None else None

    async def update_replaced_by(self, jti: str, replaced_by: str) -> bool:
        """Set a successor JTI once on a revoked token row."""
        statement = (
            update(RefreshTokenModel)
            .where(
                RefreshTokenModel.jti == jti,
                RefreshTokenModel.revoked_at.is_not(None),
                RefreshTokenModel.replaced_by.is_(None),
            )
            .values(replaced_by=replaced_by)
            .returning(RefreshTokenModel.id)
        )
        return (await self.session.scalar(statement)) is not None

    async def revoke(self, token_hash: str) -> bool:
        statement = (
            update(RefreshTokenModel)
            .where(
                RefreshTokenModel.token_hash == token_hash,
                RefreshTokenModel.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
            .returning(RefreshTokenModel.id)
        )
        return (await self.session.scalar(statement)) is not None

    async def revoke_family(self, family_id: str) -> int:
        statement = (
            update(RefreshTokenModel)
            .where(
                RefreshTokenModel.family_id == family_id,
                RefreshTokenModel.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
            .returning(RefreshTokenModel.id)
        )
        result = await self.session.scalars(statement)
        return len(result.all())

    async def delete_expired(
        self,
        expired_before: datetime,
        revoked_before: datetime,
        *,
        limit: int,
    ) -> int:
        """Skip rows in use by concurrent refresh transactions."""
        candidates = (
            select(RefreshTokenModel.id)
            .where(
                or_(
                    and_(
                        RefreshTokenModel.expires_at <= expired_before,
                        RefreshTokenModel.revoked_at.is_(None),
                    ),
                    RefreshTokenModel.revoked_at <= revoked_before,
                )
            )
            .order_by(RefreshTokenModel.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .cte()
        )
        statement = (
            delete(RefreshTokenModel)
            .where(RefreshTokenModel.id.in_(select(candidates.c.id)))
            .returning(RefreshTokenModel.id)
        )
        result = await self.session.scalars(statement)
        return len(result.all())

    async def revoke_user(self, user_id: int) -> int:
        return await self._revoke_user_sessions(user_id, telegram_only=False)

    async def revoke_telegram_sessions(self, user_id: int) -> int:
        return await self._revoke_user_sessions(user_id, telegram_only=True)

    async def _revoke_user_sessions(self, user_id: int, *, telegram_only: bool) -> int:
        statement = (
            update(RefreshTokenModel)
            .where(
                RefreshTokenModel.user_id == user_id,
                RefreshTokenModel.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
            .returning(RefreshTokenModel.id)
        )
        if telegram_only:
            statement = statement.where(RefreshTokenModel.telegram_session.is_(True))
        return len((await self.session.scalars(statement)).all())
