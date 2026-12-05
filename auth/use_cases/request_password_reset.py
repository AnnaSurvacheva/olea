from datetime import UTC, datetime
from uuid import uuid4

from auth.domain.email import email_normalization
from auth.domain.ports import UnitOfWork
from auth.domain.repositories import PasswordResetRequestRepository
from core.email import EmailEvents, PasswordResetRequested
from users.domain.repositories import UserRepository


class RequestPasswordReset:
    """Record a request before publishing its identifier for email delivery."""

    def __init__(
        self,
        user_repository: UserRepository,
        request_repository: PasswordResetRequestRepository,
        unit_of_work: UnitOfWork,
        email_events: EmailEvents,
    ) -> None:
        self.user_repository = user_repository
        self.request_repository = request_repository
        self.unit_of_work = unit_of_work
        self.email_events = email_events

    async def execute(self, email: str) -> None:
        normalized_email = email_normalization(email)
        user = await self.user_repository.get_by_email(normalized_email)
        if user is None:
            return

        now = datetime.now(UTC)
        request_id = uuid4()
        try:
            saved = await self.request_repository.begin_request(
                user.id, request_id, now
            )
            await self.unit_of_work.commit()
        except Exception:
            await self.unit_of_work.rollback()
            raise

        if saved:
            await self.email_events.publish(PasswordResetRequested(user.id, request_id))
