from dataclasses import dataclass
from datetime import time

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from notifications.domain import DeviceAlreadyRegistered, DeviceRegistration, PushTarget
from notifications.models import DeviceTokenModel, NotificationEventModel
from users.domain.exceptions import UserNotFound
from users.infrastructure.models import UsersModel


class SqlAlchemyDeviceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, user_id: int, target: PushTarget) -> DeviceRegistration:
        statement = insert(DeviceTokenModel).values(
            user_id=user_id,
            token=target.token,
            platform=target.platform,
            environment=target.environment,
        )
        registration_changed = or_(
            DeviceTokenModel.platform != statement.excluded.platform,
            DeviceTokenModel.environment != statement.excluded.environment,
        )
        row = (
            await self.session.execute(
                statement.on_conflict_do_update(
                    index_elements=[DeviceTokenModel.token],
                    set_={
                        "platform": statement.excluded.platform,
                        "environment": statement.excluded.environment,
                        "registration_id": case(
                            (registration_changed, func.gen_random_uuid()),
                            else_=DeviceTokenModel.registration_id,
                        ),
                        "registered_at": func.now(),
                    },
                    where=DeviceTokenModel.user_id == statement.excluded.user_id,
                ).returning(
                    DeviceTokenModel.id,
                    DeviceTokenModel.platform,
                    DeviceTokenModel.environment,
                )
            )
        ).one_or_none()
        if row is None:
            await self.session.rollback()
            raise DeviceAlreadyRegistered
        await self.session.commit()
        return DeviceRegistration(row.id, row.platform, row.environment)

    async def remove(self, user_id: int, token: str) -> None:
        await self.session.execute(
            delete(DeviceTokenModel).where(
                DeviceTokenModel.user_id == user_id,
                DeviceTokenModel.token == token,
            )
        )
        await self.session.commit()


@dataclass(frozen=True)
class NotificationPreferences:
    enabled: bool
    reminder_time: time | None


class SqlAlchemyNotificationPreferences:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: int) -> NotificationPreferences:
        row = (
            await self.session.execute(
                select(
                    UsersModel.notifications_enabled, UsersModel.reminder_time
                ).where(UsersModel.id == user_id)
            )
        ).one_or_none()
        if row is None:
            raise UserNotFound(user_id)
        return NotificationPreferences(*row)

    async def change(
        self, user_id: int, updates: dict[str, bool | time | None]
    ) -> NotificationPreferences:
        if not updates:
            return await self.get(user_id)
        row = (
            await self.session.execute(
                update(UsersModel)
                .where(UsersModel.id == user_id)
                .values(**updates)
                .returning(UsersModel.notifications_enabled, UsersModel.reminder_time)
            )
        ).one_or_none()
        if row is None:
            raise UserNotFound(user_id)
        if not row.notifications_enabled:
            await self.session.execute(
                update(NotificationEventModel)
                .where(
                    NotificationEventModel.user_id == user_id,
                    NotificationEventModel.status == "pending",
                )
                .values(status="skipped", reason="notifications_disabled")
            )
        await self.session.commit()
        return NotificationPreferences(*row)
