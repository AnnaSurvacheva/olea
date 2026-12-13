from datetime import UTC, datetime

from auth.domain.exceptions import InvalidPasswordResetToken
from auth.domain.password import validate_password
from auth.domain.ports import PasswordHasher, PasswordResetTokenService, UnitOfWork
from auth.domain.repositories import (
    PasswordResetTokenRepository,
    RefreshTokenRepository,
)
from users.domain.repositories import UserRepository


class ConfirmPasswordReset:
    """Validate a reset token, update the password, and consume the token."""

    def __init__(
        self,
        user_repository: UserRepository,
        token_repository: PasswordResetTokenRepository,
        token_service: PasswordResetTokenService,
        password_hasher: PasswordHasher,
        unit_of_work: UnitOfWork,
        refresh_token_repository: RefreshTokenRepository,
    ) -> None:
        self.user_repository = user_repository
        self.token_repository = token_repository
        self.token_service = token_service
        self.password_hasher = password_hasher
        self.unit_of_work = unit_of_work
        self.refresh_token_repository = refresh_token_repository

    async def execute(self, plain_token: str, new_password: str) -> None:
        token_hash = self.token_service.hash_token(plain_token)
        now = datetime.now(UTC)
        try:
            reset_token = await self.token_repository.get_by_hash(token_hash)
            if (
                reset_token is None
                or reset_token.consumed_at is not None
                or reset_token.expires_at <= now
            ):
                raise InvalidPasswordResetToken()

            user = await self.user_repository.get(reset_token.user_id)
            if user is None:
                raise InvalidPasswordResetToken()

            validate_password(new_password, user.email)
            await self.unit_of_work.rollback()
            password_hash = await self.password_hasher.hash_in_thread(new_password)
            locked_token = await self.token_repository.get_by_hash_for_update(
                token_hash
            )
            if locked_token is None or locked_token.user_id != user.id:
                raise InvalidPasswordResetToken()
            if not await self.token_repository.consume(token_hash, datetime.now(UTC)):
                raise InvalidPasswordResetToken()
            await self.user_repository.update_password_hash(user.id, password_hash)
            await self.refresh_token_repository.revoke_user(user.id)
            await self.unit_of_work.commit()
        except Exception:
            await self.unit_of_work.rollback()
            raise


ResetPassword = ConfirmPasswordReset
