from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.infrastructure.models import PasswordResetTokenModel, TelegramLaunchModel
from core.settings import get_settings
from entries.infrastructure.models import EntryRequestModel
from infrastructure.tasks.cleanup import cleanup_metadata
from notifications.models import NotificationEventModel
from users.infrastructure.models import UsersModel


@pytest.mark.integration
async def test_retention_removes_expired_metadata_and_can_retry(
    session: AsyncSession,
) -> None:
    now = datetime(2030, 1, 1, tzinfo=UTC)
    old = now - timedelta(days=31)
    user = UsersModel(
        email="retention@example.com",
        role="user",
        password_reset_request_id=uuid4(),
        password_reset_requested_at=old,
    )
    session.add(user)
    await session.flush()
    for number, instant in enumerate((old, now + timedelta(minutes=5))):
        session.add_all(
            [
                PasswordResetTokenModel(
                    user_id=user.id, token_hash=str(number), expires_at=instant
                ),
                TelegramLaunchModel(digest=str(number), expires_at=instant),
                EntryRequestModel(
                    user_id=user.id,
                    key=str(number),
                    request_hash=str(number),
                    created_at=instant,
                ),
                NotificationEventModel(
                    user_id=user.id, local_date=instant.date(), expires_at=instant
                ),
            ]
        )
    await session.commit()
    first = await cleanup_metadata(session, get_settings(), now)
    assert first == {
        "reset_token": 1,
        "telegram_launch": 1,
        "entry_replay": 1,
        "notification": 1,
        "pending_reset": 1,
    }
    assert await cleanup_metadata(session, get_settings(), now) == dict.fromkeys(
        first, 0
    )
    assert (await session.scalars(select(EntryRequestModel.key))).all() == ["1"]
    assert (await session.scalars(select(TelegramLaunchModel.digest))).all() == ["1"]
    assert (
        await session.scalars(select(PasswordResetTokenModel.token_hash))
    ).all() == ["1"]
    assert (await session.scalars(select(NotificationEventModel.expires_at))).all() == [
        now + timedelta(minutes=5)
    ]
    await session.refresh(user)
    assert user.password_reset_request_id is None
