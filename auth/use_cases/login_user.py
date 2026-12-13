from datetime import UTC, datetime, timedelta
from uuid import uuid4

from auth.domain.email import email_normalization
from auth.domain.entities.login_result import LoginResult
from auth.domain.exceptions import InvalidCredentials
from auth.domain.ports import (
    PasswordHasher,
    RefreshTokenService,
    TokenService,
    UnitOfWork,
)
from auth.domain.repositories import RefreshTokenRepository
from observability.metrics import LOGINS
from users.domain.repositories import UserRepository


class LoginUser:
    """Authenticate credentials and a new refresh-token family."""

    def __init__(
        self,
        user_repository: UserRepository,
        refresh_token_repository: RefreshTokenRepository,
        password_hasher: PasswordHasher,
        dummy_password_hash: str,
        token_service: TokenService,
        refresh_token_service: RefreshTokenService,
        unit_of_work: UnitOfWork,
        access_token_ttl_seconds: int,
        refresh_token_ttl_days: int,
    ) -> None:
        """Receive domain ports and policy values required for login."""
        self.user_repository = user_repository
        self.refresh_token_repository = refresh_token_repository
        self.password_hasher = password_hasher
        self.dummy_password_hash = dummy_password_hash
        self.token_service = token_service
        self.refresh_token_service = refresh_token_service
        self.unit_of_work = unit_of_work
        self.access_token_ttl_seconds = access_token_ttl_seconds
        self.refresh_token_ttl_days = refresh_token_ttl_days

    async def execute(self, email: str, password: str) -> LoginResult:
        """Validate credentials and return an access/refresh token pair."""
        normalized_email = email_normalization(email)

        credentials = await self.user_repository.get_credentials_by_email(
            normalized_email
        )
        # Release the read transaction before expensive password verification.
        await self.unit_of_work.rollback()

        if credentials is None or credentials.hashed_password is None:
            await self.password_hasher.verify_in_thread(
                password,
                self.dummy_password_hash,
            )
            LOGINS.labels(result="invalid_credentials").inc()
            raise InvalidCredentials()

        password_is_valid = await self.password_hasher.verify_in_thread(
            password,
            credentials.hashed_password,
        )

        if not password_is_valid:
            LOGINS.labels(result="invalid_credentials").inc()
            raise InvalidCredentials()
        new_password_hash = None
        if self.password_hasher.needs_rehash(credentials.hashed_password):
            new_password_hash = await self.password_hasher.hash_in_thread(password)

        try:
            if not await self.user_repository.lock_current_password(
                credentials.user.id, credentials.hashed_password
            ):
                LOGINS.labels(result="invalid_credentials").inc()
                raise InvalidCredentials()
            if new_password_hash is not None:
                await self.user_repository.update_password_hash(
                    credentials.user.id, new_password_hash
                )
        except Exception:
            await self.unit_of_work.rollback()
            raise

        return await self.issue_session(credentials.user.id)

    async def issue_session(
        self, user_id: int, *, telegram_session: bool = False
    ) -> LoginResult:
        """Issue a session after the caller has verified the user's identity."""
        try:
            family_id = str(uuid4())
            access_token = self.token_service.issue_access(user_id, family_id)
            generated_refresh_token = self.refresh_token_service.generate()
            await self.refresh_token_repository.create(
                user_id=user_id,
                token_hash=generated_refresh_token.token_hash,
                family_id=family_id,
                jti=str(uuid4()),
                expires_at=datetime.now(UTC)
                + timedelta(days=self.refresh_token_ttl_days),
                telegram_session=telegram_session,
            )
            await self.unit_of_work.commit()
        except Exception:
            await self.unit_of_work.rollback()
            raise

        LOGINS.labels(result="success").inc()
        return LoginResult(
            access_token=access_token,
            refresh_token=generated_refresh_token.plain_token,
            expires_in=self.access_token_ttl_seconds,
        )
