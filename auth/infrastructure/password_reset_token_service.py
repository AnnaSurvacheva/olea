import hashlib
import secrets

from auth.domain.entities.password_reset_token import GeneratedPasswordResetToken


class OpaquePasswordResetTokenService:
    """Generate random reset tokens while storing only their SHA-256 digests."""

    def generate(self) -> GeneratedPasswordResetToken:
        plain_token = secrets.token_urlsafe(32)
        return GeneratedPasswordResetToken(
            plain_token=plain_token,
            token_hash=self.hash_token(plain_token),
        )

    @staticmethod
    def hash_token(plain_token: str) -> str:
        return hashlib.sha256(plain_token.encode("utf-8")).hexdigest()
