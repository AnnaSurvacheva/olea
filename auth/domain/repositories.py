"""Repository contracts for authentication data."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from auth.domain.entities.password_reset_token import PasswordResetToken
from auth.domain.entities.refresh_token import RefreshToken


class RefreshTokenRepository(Protocol):
    """Describes storage operations for refresh tokens."""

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
        """Store a refresh-token hash and return the persisted token."""
        ...

    async def get_by_hash_for_update(self, token_hash: str) -> RefreshToken | None:
        """Find a token by digest and lock its row for the current transaction."""
        ...

    async def revoke(self, token_hash: str) -> bool:
        """Revoke one active token; return whether a row was updated."""
        ...

    async def update_replaced_by(self, jti: str, replaced_by: str) -> bool:
        """Link a revoked token to its successor JTI."""
        ...

    async def revoke_family(self, family_id: str) -> int:
        """Revoke all active tokens in a family and return the number updated."""
        ...

    async def delete_expired(
        self,
        expired_before: datetime,
        revoked_before: datetime,
        *,
        limit: int,
    ) -> int:
        """Delete a bounded batch of expired or long-revoked tokens."""
        ...

    async def revoke_user(self, user_id: int) -> int:
        """Revoke every active refresh token belonging to a user."""
        ...


class PasswordResetTokenRepository(Protocol):
    """Describes storage operations for one-time password-reset tokens."""

    async def create(
        self,
        user_id: int,
        token_hash: str,
        expires_at: datetime,
    ) -> None:
        """Persist a token digest for a recorded request."""
        ...

    async def get_by_hash(self, token_hash: str) -> PasswordResetToken | None:
        """Read a token before expensive password hashing starts."""
        ...

    async def get_by_hash_for_update(
        self,
        token_hash: str,
    ) -> PasswordResetToken | None:
        """Find and lock a token by its one-way digest."""
        ...

    async def consume(self, token_hash: str, now: datetime) -> bool:
        """Atomically consume an unexpired, unused token."""
        ...


class PasswordResetRequestRepository(Protocol):
    async def begin_request(
        self, user_id: int, request_id: UUID, now: datetime
    ) -> bool:
        """Record the current request for durable delivery."""
