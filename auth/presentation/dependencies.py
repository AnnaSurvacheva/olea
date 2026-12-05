from typing import Annotated

from fastapi import BackgroundTasks, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from auth.infrastructure.jwt_service import JwtTokenService
from auth.infrastructure.password_hasher import Argon2PasswordHasher
from auth.infrastructure.password_reset_token_service import (
    OpaquePasswordResetTokenService,
)
from auth.infrastructure.refresh_token_service import OpaqueRefreshTokenService
from auth.infrastructure.repositories.password_reset_token_repository import (
    SqlAlchemyPasswordResetTokenRepository,
)
from auth.infrastructure.repositories.refresh_token_repository import (
    SqlAlchemyRefreshTokenRepository,
)
from auth.infrastructure.security_logger import LoggingSecurityEventLogger
from auth.infrastructure.unit_of_work import SqlAlchemyUnitOfWork
from auth.use_cases.login_user import LoginUser
from auth.use_cases.logout import Logout
from auth.use_cases.purge_expired_tokens import PurgeExpiredTokens
from auth.use_cases.refresh_session import RefreshSession
from auth.use_cases.register_user import RegisterUser
from auth.use_cases.request_password_reset import RequestPasswordReset
from auth.use_cases.reset_password import ResetPassword
from core.database import get_session
from core.email import EmailEvent, EmailEvents
from core.settings import Settings, get_settings
from core.task_dispatcher import TaskDispatcher
from core.task_routes import get_task_dispatcher
from infrastructure.tasks.email_events import TaskEmailEvents
from users.domain.repositories import UserRepository
from users.infrastructure.repositories.user_repository import (
    SqlAlchemyUserRepository,
)


class BackgroundEmailEvents:
    def __init__(self, tasks: BackgroundTasks, events: EmailEvents) -> None:
        self.tasks = tasks
        self.events = events

    async def publish(self, event: EmailEvent) -> None:
        self.tasks.add_task(self.events.publish, event)


def get_email_events(
    background: BackgroundTasks,
    dispatcher: Annotated[TaskDispatcher, Depends(get_task_dispatcher)],
) -> EmailEvents:
    return BackgroundEmailEvents(background, TaskEmailEvents(dispatcher))


def get_register_user(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    events: Annotated[EmailEvents, Depends(get_email_events)],
) -> RegisterUser:
    repository: UserRepository = SqlAlchemyUserRepository(session)
    password_hasher = Argon2PasswordHasher(
        time_cost=settings.argon2_time_cost,
        memory_cost=settings.argon2_memory_cost,
        parallelism=settings.argon2_parallelism,
    )
    return RegisterUser(repository, password_hasher, events)


def get_login_user(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> LoginUser:
    repository: UserRepository = SqlAlchemyUserRepository(session)
    refresh_token_repository = SqlAlchemyRefreshTokenRepository(session)
    password_hasher = Argon2PasswordHasher(
        time_cost=settings.argon2_time_cost,
        memory_cost=settings.argon2_memory_cost,
        parallelism=settings.argon2_parallelism,
    )
    token_service = JwtTokenService(settings)
    refresh_token_service = OpaqueRefreshTokenService()
    unit_of_work = SqlAlchemyUnitOfWork(session)
    access_token_ttl_seconds = settings.access_token_ttl_minutes * 60
    return LoginUser(
        user_repository=repository,
        refresh_token_repository=refresh_token_repository,
        password_hasher=password_hasher,
        dummy_password_hash=settings.dummy_password_hash,
        token_service=token_service,
        refresh_token_service=refresh_token_service,
        unit_of_work=unit_of_work,
        access_token_ttl_seconds=access_token_ttl_seconds,
        refresh_token_ttl_days=settings.refresh_token_ttl_days,
    )


def get_refresh_session(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RefreshSession:
    """Build the refresh-session use case with request-scoped persistence."""
    return RefreshSession(
        refresh_token_repository=SqlAlchemyRefreshTokenRepository(session),
        refresh_token_service=OpaqueRefreshTokenService(),
        token_service=JwtTokenService(settings),
        security_event_logger=LoggingSecurityEventLogger(),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        access_token_ttl_seconds=settings.access_token_ttl_minutes * 60,
        refresh_token_ttl_days=settings.refresh_token_ttl_days,
    )


def get_logout(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Logout:
    """Build the logout use case with request-scoped persistence."""
    return Logout(
        refresh_token_repository=SqlAlchemyRefreshTokenRepository(session),
        refresh_token_service=OpaqueRefreshTokenService(),
        unit_of_work=SqlAlchemyUnitOfWork(session),
    )


def get_purge_expired_tokens(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PurgeExpiredTokens:
    """Build the cleanup use case for scheduled application jobs."""
    return PurgeExpiredTokens(
        refresh_token_repository=SqlAlchemyRefreshTokenRepository(session),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        revoked_token_retention_days=settings.revoked_refresh_token_retention_days,
    )


def get_request_password_reset(
    session: Annotated[AsyncSession, Depends(get_session)],
    events: Annotated[EmailEvents, Depends(get_email_events)],
) -> RequestPasswordReset:
    return RequestPasswordReset(
        user_repository=SqlAlchemyUserRepository(session),
        request_repository=SqlAlchemyPasswordResetTokenRepository(session),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        email_events=events,
    )


def get_reset_password(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ResetPassword:
    return ResetPassword(
        user_repository=SqlAlchemyUserRepository(session),
        token_repository=SqlAlchemyPasswordResetTokenRepository(session),
        token_service=OpaquePasswordResetTokenService(),
        password_hasher=Argon2PasswordHasher(
            time_cost=settings.argon2_time_cost,
            memory_cost=settings.argon2_memory_cost,
            parallelism=settings.argon2_parallelism,
        ),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        refresh_token_repository=SqlAlchemyRefreshTokenRepository(session),
    )
