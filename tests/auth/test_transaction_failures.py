from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from auth.domain.entities.password_reset_token import PasswordResetToken
from auth.domain.entities.refresh_token import GeneratedRefreshToken, RefreshToken
from auth.domain.entities.user_credentials import UserCredentials
from auth.domain.exceptions import InvalidPasswordResetToken, InvalidRefreshToken
from auth.domain.ports import PasswordHasher
from auth.domain.repositories import (
    PasswordResetTokenRepository,
    RefreshTokenRepository,
)
from auth.infrastructure.password_reset_token_service import (
    OpaquePasswordResetTokenService,
)
from auth.infrastructure.refresh_token_service import OpaqueRefreshTokenService
from auth.presentation.dependencies import get_purge_expired_tokens
from auth.use_cases.login_user import LoginUser
from auth.use_cases.logout import Logout
from auth.use_cases.purge_expired_tokens import PurgeExpiredTokens
from auth.use_cases.refresh_session import RefreshSession
from auth.use_cases.request_password_reset import RequestPasswordReset
from auth.use_cases.reset_password import ResetPassword
from core.settings import Settings
from users.domain.entities.user import User
from users.domain.repositories import UserChanges, UserRepository


class TrackingUnitOfWork:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakeUserRepository(UserRepository):
    def __init__(self, user: User | None) -> None:
        self.user = user
        self.password_hash: str | None = None

    async def get_by_email(self, email: str) -> User | None:
        return self.user if self.user is not None and email == self.user.email else None

    async def create(
        self,
        email: str,
        hashed_password: str,
        timezone: str,
        display_name: str | None = None,
        locale: str = "en",
    ) -> User:
        raise NotImplementedError

    async def get(self, user_id: int) -> User | None:
        return self.user if self.user is not None and user_id == self.user.id else None

    async def update(self, user_id: int, changes: UserChanges) -> User | None:
        raise NotImplementedError

    async def delete(self, user_id: int) -> bool:
        raise NotImplementedError

    async def get_credentials_by_email(self, email: str) -> UserCredentials | None:
        if self.user is None or self.user.email != email:
            return None
        return UserCredentials(user=self.user, hashed_password="stored-hash")

    async def update_password_hash(self, user_id: int, hashed_password: str) -> None:
        self.password_hash = hashed_password

    async def lock_current_password(self, user_id: int, expected_hash: str) -> bool:
        return (
            self.user is not None
            and self.user.id == user_id
            and expected_hash == (self.password_hash or "stored-hash")
        )


class FakePasswordHasher(PasswordHasher):
    def hash(self, password: str) -> str:
        return f"hashed:{password}"

    def verify(self, password: str, hashed_password: str) -> bool:
        return hashed_password == self.hash(password)

    async def verify_in_thread(self, password: str, hashed_password: str) -> bool:
        return True

    async def hash_in_thread(self, password: str) -> str:
        return f"hashed:{password}"

    def needs_rehash(self, hashed_password: str) -> bool:
        return False


def _make_user() -> User:
    return User(
        id=1,
        email="anna@example.com",
        display_name=None,
        timezone="UTC",
        created_at=datetime.now(UTC),
    )


class FakeRefreshRepository(RefreshTokenRepository):
    async def revoke_user(self, user_id: int) -> int:
        return 0

    def __init__(
        self,
        *,
        revoke_result: bool = True,
        link_result: bool = True,
        fail_create: bool = False,
    ) -> None:
        self.revoke_result = revoke_result
        self.link_result = link_result
        self.fail_create = fail_create
        self.token = RefreshToken(
            id=1,
            user_id=1,
            token_hash=OpaqueRefreshTokenService().hash_token("refresh"),
            family_id="family",
            jti="old-jti",
            expires_at=datetime.now(UTC) + timedelta(days=1),
            revoked_at=None,
            replaced_by=None,
            created_at=datetime.now(UTC),
        )

    async def get_by_hash_for_update(self, token_hash: str) -> RefreshToken | None:
        return self.token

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
        if self.fail_create:
            raise RuntimeError("create failed")
        return RefreshToken(
            id=2,
            user_id=user_id,
            token_hash=token_hash,
            family_id=family_id,
            jti=jti,
            expires_at=expires_at,
            revoked_at=None,
            replaced_by=None,
            created_at=datetime.now(UTC),
            telegram_session=telegram_session,
        )

    async def revoke(self, token_hash: str) -> bool:
        return self.revoke_result

    async def update_replaced_by(self, jti: str, replaced_by: str) -> bool:
        return self.link_result

    async def revoke_family(self, family_id: str) -> int:
        return 0

    async def delete_expired(
        self,
        expired_before: datetime,
        revoked_before: datetime,
        *,
        limit: int,
    ) -> int:
        return 0


@pytest.mark.asyncio
async def test_login_rolls_back_if_refresh_token_persistence_fails() -> None:
    class FailingRefreshRepository(FakeRefreshRepository):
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
            raise RuntimeError("persistence failed")

    user_repository = FakeUserRepository(_make_user())
    unit_of_work = TrackingUnitOfWork()
    use_case = LoginUser(
        user_repository=user_repository,
        refresh_token_repository=FailingRefreshRepository(),
        password_hasher=FakePasswordHasher(),
        dummy_password_hash="dummy-hash",
        token_service=SimpleNamespace(issue_access=lambda user_id, family_id: "access"),
        refresh_token_service=SimpleNamespace(
            generate=lambda: GeneratedRefreshToken("refresh", "digest")
        ),
        unit_of_work=unit_of_work,
        access_token_ttl_seconds=60,
        refresh_token_ttl_days=30,
    )

    with pytest.raises(RuntimeError, match="persistence failed"):
        await use_case.execute("anna@example.com", "ValidPass1")

    assert unit_of_work.rollbacks == 2
    assert unit_of_work.commits == 0


@pytest.mark.asyncio
async def test_logout_rolls_back_if_repository_fails() -> None:
    class FailingRepository(FakeRefreshRepository):
        async def get_by_hash_for_update(
            self,
            token_hash: str,
        ) -> RefreshToken | None:
            raise RuntimeError("lookup failed")

    unit_of_work = TrackingUnitOfWork()
    use_case = Logout(
        refresh_token_repository=FailingRepository(),
        refresh_token_service=OpaqueRefreshTokenService(),
        unit_of_work=unit_of_work,
    )

    with pytest.raises(RuntimeError, match="lookup failed"):
        await use_case.execute("refresh")

    assert unit_of_work.rollbacks == 1


@pytest.mark.asyncio
async def test_purge_rolls_back_if_repository_fails() -> None:
    class FailingRepository(FakeRefreshRepository):
        async def delete_expired(
            self,
            expired_before: datetime,
            revoked_before: datetime,
            *,
            limit: int,
        ) -> int:
            raise RuntimeError("cleanup failed")

    unit_of_work = TrackingUnitOfWork()
    use_case = PurgeExpiredTokens(
        refresh_token_repository=FailingRepository(),
        unit_of_work=unit_of_work,
        revoked_token_retention_days=30,
    )

    with pytest.raises(RuntimeError, match="cleanup failed"):
        await use_case.execute()

    assert unit_of_work.rollbacks == 1


def _make_refresh_use_case(
    repository: FakeRefreshRepository,
    unit_of_work: TrackingUnitOfWork,
) -> RefreshSession:
    return RefreshSession(
        refresh_token_repository=repository,
        refresh_token_service=SimpleNamespace(
            hash_token=OpaqueRefreshTokenService().hash_token,
            generate=lambda: GeneratedRefreshToken("replacement", "new-digest"),
        ),
        token_service=SimpleNamespace(issue_access=lambda user_id, family_id: "access"),
        security_event_logger=SimpleNamespace(
            log_refresh_token_reuse=lambda **kwargs: None
        ),
        unit_of_work=unit_of_work,
        access_token_ttl_seconds=60,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("repository", "error"),
    [
        (FakeRefreshRepository(revoke_result=False), InvalidRefreshToken),
        (FakeRefreshRepository(link_result=False), InvalidRefreshToken),
        (FakeRefreshRepository(fail_create=True), RuntimeError),
    ],
)
async def test_refresh_rolls_back_on_partial_rotation_failure(
    repository: FakeRefreshRepository,
    error: type[Exception],
) -> None:
    unit_of_work = TrackingUnitOfWork()
    use_case = _make_refresh_use_case(repository, unit_of_work)

    with pytest.raises(error):
        await use_case.execute("refresh")

    assert unit_of_work.rollbacks == 1


class FakePasswordResetRepository(PasswordResetTokenRepository):
    async def get_by_hash(self, token_hash: str) -> PasswordResetToken | None:
        return await self.get_by_hash_for_update(token_hash)

    async def create(
        self,
        user_id: int,
        token_hash: str,
        expires_at: datetime,
    ) -> None:
        return None

    async def get_by_hash_for_update(
        self,
        token_hash: str,
    ) -> PasswordResetToken | None:
        return None

    async def consume(self, token_hash: str, now: datetime) -> bool:
        return False


@pytest.mark.asyncio
async def test_password_reset_request_rolls_back_if_token_persistence_fails() -> None:
    class FailingRequestRepository:
        async def begin_request(
            self, user_id: int, request_id: UUID, now: datetime
        ) -> bool:
            raise RuntimeError("token persistence failed")

    unit_of_work = TrackingUnitOfWork()
    events = AsyncMock()
    use_case = RequestPasswordReset(
        user_repository=FakeUserRepository(_make_user()),
        request_repository=FailingRequestRepository(),
        unit_of_work=unit_of_work,
        email_events=events,
    )

    with pytest.raises(RuntimeError, match="token persistence failed"):
        await use_case.execute("anna@example.com")

    assert unit_of_work.rollbacks == 1
    events.publish.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["missing-user", "token-consumed"])
async def test_password_reset_rejects_races_and_missing_users(
    failure: str,
) -> None:
    class FakeTokenRepository(FakePasswordResetRepository):
        async def get_by_hash_for_update(
            self,
            token_hash: str,
        ) -> PasswordResetToken:
            return PasswordResetToken(
                id=1,
                user_id=1,
                token_hash=token_hash,
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
                consumed_at=None,
            )

    user = None if failure == "missing-user" else _make_user()
    user_repository = FakeUserRepository(user)
    unit_of_work = TrackingUnitOfWork()
    use_case = ResetPassword(
        user_repository=user_repository,
        token_repository=FakeTokenRepository(),
        refresh_token_repository=FakeRefreshRepository(),
        token_service=OpaquePasswordResetTokenService(),
        password_hasher=FakePasswordHasher(),
        unit_of_work=unit_of_work,
    )

    with pytest.raises(InvalidPasswordResetToken):
        await use_case.execute("reset", "NewSecurePass2")

    assert unit_of_work.rollbacks == (1 if failure == "missing-user" else 2)


def test_dependency_factory_creates_cleanup_service(
    auth_settings: Settings,
) -> None:
    session = SimpleNamespace()
    cleanup = get_purge_expired_tokens(session, auth_settings)  # type: ignore[arg-type]

    assert isinstance(cleanup, PurgeExpiredTokens)
