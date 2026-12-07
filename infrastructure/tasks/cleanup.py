from celery import shared_task  # type: ignore[import-untyped]
from celery.utils.log import get_task_logger  # type: ignore[import-untyped]

from auth.infrastructure.repositories.refresh_token_repository import (
    SqlAlchemyRefreshTokenRepository,
)
from auth.infrastructure.unit_of_work import SqlAlchemyUnitOfWork
from auth.use_cases.purge_expired_tokens import PurgeExpiredTokens
from core.settings import get_settings
from infrastructure.tasks.base import ReliableTask, run_async
from infrastructure.tasks.database import task_sessions
from infrastructure.tasks.schedule import CLEANUP_TOKENS

logger = get_task_logger(__name__)


async def cleanup_tokens(retention_days: int) -> int:
    async with task_sessions() as sessions, sessions() as session:
        return await PurgeExpiredTokens(
            SqlAlchemyRefreshTokenRepository(session),
            SqlAlchemyUnitOfWork(session),
            retention_days,
        ).execute()


@shared_task(name=CLEANUP_TOKENS, base=ReliableTask)  # type: ignore[untyped-decorator]
def cleanup_expired_tokens() -> int:
    deleted = run_async(
        cleanup_tokens(get_settings().revoked_refresh_token_retention_days)
    )
    logger.info("refresh token cleanup deleted=%s", deleted)
    return deleted
