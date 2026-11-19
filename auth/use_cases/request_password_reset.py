from datetime import UTC, datetime, timedelta

from auth.domain.email import email_normalization
from auth.domain.entities.password_reset_token import PasswordResetDelivery
from auth.domain.ports import PasswordResetTokenService, UnitOfWork
from auth.domain.repositories import PasswordResetTokenRepository
from users.domain.repositories import UserRepository


class RequestPasswordReset:
    """Create an expiring one-time password-reset request if the user exists."""

    def __init__(
        self,
        user_repository: UserRepository,
        token_repository: PasswordResetTokenRepository,
        token_service: PasswordResetTokenService,
        unit_of_work: UnitOfWork,
        token_ttl_minutes: int,
    ) -> None:
        self.user_repository = user_repository
        self.token_repository = token_repository
        self.token_service = token_service
        self.unit_of_work = unit_of_work
        self.token_ttl_minutes = token_ttl_minutes

    async def execute(self, email: str) -> PasswordResetDelivery | None:
        normalized_email = email_normalization(email)
        user = await self.user_repository.get_by_email(normalized_email)
        if user is None:
            return None

        now = datetime.now(UTC)
        generated = self.token_service.generate()
        try:
            await self.token_repository.create(
                user_id=user.id,
                token_hash=generated.token_hash,
                expires_at=now + timedelta(minutes=self.token_ttl_minutes),
                now=now,
            )
            await self.unit_of_work.commit()
        except Exception:
            await self.unit_of_work.rollback()
            raise

        return PasswordResetDelivery(
            email=user.email,
            plain_token=generated.plain_token,
        )
