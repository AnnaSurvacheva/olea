"""Remove expired and long-revoked refresh-token records."""

from datetime import UTC, datetime, timedelta

from auth.domain.ports import UnitOfWork
from auth.domain.repositories import RefreshTokenRepository


class PurgeExpiredTokens:
    """Purge refresh-token rows no longer needed for validation or replay checks."""

    def __init__(
        self,
        refresh_token_repository: RefreshTokenRepository,
        unit_of_work: UnitOfWork,
        revoked_token_retention_days: int,
        batch_size: int = 500,
    ) -> None:
        """Receive persistence, transaction, and revocation-retention policy."""
        self.refresh_token_repository = refresh_token_repository
        self.unit_of_work = unit_of_work
        self.revoked_token_retention_days = revoked_token_retention_days
        self.batch_size = batch_size

    async def execute(self, now: datetime | None = None) -> int:
        """Delete expired or long-revoked rows and return the deleted row count."""
        cleanup_time = now or datetime.now(UTC)
        cutoff = cleanup_time - timedelta(days=self.revoked_token_retention_days)
        total = 0
        try:
            while True:
                deleted_count = await self.refresh_token_repository.delete_expired(
                    expired_before=cutoff, revoked_before=cutoff, limit=self.batch_size
                )
                await self.unit_of_work.commit()
                total += deleted_count
                if deleted_count < self.batch_size:
                    return total
        except Exception:
            await self.unit_of_work.rollback()
            raise
