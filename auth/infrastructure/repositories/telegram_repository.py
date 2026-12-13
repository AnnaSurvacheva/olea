from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from auth.domain.telegram import MAX_INIT_DATA_AGE_SECONDS, TelegramIdentity
from auth.infrastructure.models import TelegramAccountModel, TelegramLaunchModel
from users.infrastructure.models import UsersModel


class SqlAlchemyTelegramRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def linked_identity(self, user_id: int) -> int | None:
        return await self.session.scalar(
            select(TelegramAccountModel.telegram_user_id).where(
                TelegramAccountModel.user_id == user_id
            )
        )

    async def connect(self, user_id: int, telegram_user_id: int) -> bool:
        linked = await self.session.scalar(
            insert(TelegramAccountModel)
            .values(telegram_user_id=telegram_user_id, user_id=user_id)
            .on_conflict_do_nothing()
            .returning(TelegramAccountModel.user_id)
        )
        return linked is not None

    async def disconnect(self, user_id: int) -> None:
        await self.session.execute(
            delete(TelegramAccountModel).where(TelegramAccountModel.user_id == user_id)
        )

    async def locked_account(
        self, telegram_user_id: int
    ) -> TelegramAccountModel | None:
        # Match the user-first lock order used by refresh, reset and unlink.
        user_id = await self.session.scalar(
            select(UsersModel.id)
            .join(TelegramAccountModel, TelegramAccountModel.user_id == UsersModel.id)
            .where(TelegramAccountModel.telegram_user_id == telegram_user_id)
            .with_for_update(of=UsersModel, key_share=True)
        )
        if user_id is None:
            return None
        # Re-read the link after waiting for a concurrent unlink or account deletion.
        return await self.session.scalar(
            select(TelegramAccountModel).where(
                TelegramAccountModel.telegram_user_id == telegram_user_id,
                TelegramAccountModel.user_id == user_id,
            )
        )

    async def consume_launch(self, identity: TelegramIdentity) -> bool:
        # Keep the digest for the widest allowed validity window so a later
        # configuration change cannot make a consumed payload reusable.
        expires_at = datetime.fromtimestamp(
            identity.auth_date + MAX_INIT_DATA_AGE_SECONDS + 1, UTC
        )
        consumed = await self.session.scalar(
            insert(TelegramLaunchModel)
            .values(digest=identity.launch_digest, expires_at=expires_at)
            .on_conflict_do_nothing()
            .returning(TelegramLaunchModel.digest)
        )
        return consumed is not None
