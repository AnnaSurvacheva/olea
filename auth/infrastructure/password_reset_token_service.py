import hashlib
import hmac
import secrets
from uuid import UUID

from auth.domain.entities.password_reset_token import GeneratedPasswordResetToken


class OpaquePasswordResetTokenService:
    """Generate random reset tokens while storing only their SHA-256 digests."""

    def generate(self) -> GeneratedPasswordResetToken:
        plain_token = secrets.token_urlsafe(32)
        return GeneratedPasswordResetToken(
            plain_token=plain_token,
            token_hash=self.hash_token(plain_token),
        )

    def for_request(self, request_id: UUID, key: str) -> GeneratedPasswordResetToken:
        """Recreate the same link on delivery retries without persisting its secret."""
        plain_token = hmac.digest(
            key.encode(), b"olea-password-reset\0" + request_id.bytes, "sha256"
        ).hex()
        return GeneratedPasswordResetToken(
            plain_token=plain_token,
            token_hash=self.hash_token(plain_token),
        )

    @staticmethod
    def hash_token(plain_token: str) -> str:
        return hashlib.sha256(plain_token.encode("utf-8")).hexdigest()
