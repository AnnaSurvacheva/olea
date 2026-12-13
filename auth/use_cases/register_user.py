from auth.domain.email import email_normalization
from auth.domain.password import validate_password
from auth.domain.ports import PasswordHasher
from core.email import EmailEvents, UserRegistered
from core.localization import DEFAULT_LOCALE
from observability.metrics import REGISTRATIONS
from users.domain.entities.user import User
from users.domain.repositories import UserRepository
from users.domain.timezones import validate_timezone


class RegisterUser:
    def __init__(
        self,
        user_repository: UserRepository,
        password_hasher: PasswordHasher,
        email_events: EmailEvents | None = None,
    ) -> None:
        self.user_repository = user_repository
        self.password_hasher = password_hasher
        self.email_events = email_events

    async def execute(
        self,
        email: str,
        password: str,
        timezone: str = "UTC",
        display_name: str | None = None,
        locale: str = DEFAULT_LOCALE,
    ) -> User:
        normalized_email = email_normalization(email)

        validate_password(password, normalized_email)
        validate_timezone(timezone)

        hashed_password = await self.password_hasher.hash_in_thread(password)

        user = await self.user_repository.create(
            email=normalized_email,
            hashed_password=hashed_password,
            timezone=timezone,
            display_name=display_name,
            **({"locale": locale} if locale != DEFAULT_LOCALE else {}),
        )
        REGISTRATIONS.inc()
        if self.email_events is not None:
            await self.email_events.publish(UserRegistered(user.id))
        return user
