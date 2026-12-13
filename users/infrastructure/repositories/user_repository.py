"""SQLAlchemy implementation of the user repository."""

from uuid import UUID

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from auth.domain.entities.access_session import AccessSession
from auth.domain.entities.user_credentials import UserCredentials
from auth.domain.exceptions import EmailAlreadyRegistered
from auth.infrastructure.models import RefreshTokenModel
from users.domain.entities.user import User
from users.domain.exceptions import UserNotFound
from users.domain.repositories import UserChanges, UserRepository
from users.infrastructure.mappers import to_entity
from users.infrastructure.models import UsersModel

_PROFILE_COLUMNS = load_only(
    UsersModel.id,
    UsersModel.email,
    UsersModel.display_name,
    UsersModel.timezone,
    UsersModel.locale,
    UsersModel.created_at,
    UsersModel.role,
    UsersModel.profile_cache_version,
    UsersModel.mood_cache_version,
    raiseload=True,
)


def _active_session(access: AccessSession) -> ColumnElement[bool]:
    return (
        select(RefreshTokenModel.id)
        .where(
            RefreshTokenModel.family_id == access.family_id,
            RefreshTokenModel.user_id == access.user_id,
            RefreshTokenModel.revoked_at.is_(None),
            RefreshTokenModel.expires_at > func.now(),
        )
        .exists()
    )


class SqlAlchemyUserRepository(UserRepository):
    """Stores users in PostgreSQL and returns only domain entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        email: str,
        hashed_password: str,
        timezone: str,
        display_name: str | None = None,
        locale: str = "en",
    ) -> User:
        """Save a new user and return it."""
        model = UsersModel(
            email=email,
            hashed_password=hashed_password,
            timezone=timezone,
            display_name=display_name,
            role="user",
            locale=locale,
        )
        self.session.add(model)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            original_error: BaseException | None = exc.orig
            constraint_name = None
            while original_error is not None and constraint_name is None:
                constraint_name = getattr(
                    getattr(original_error, "diag", None),
                    "constraint_name",
                    None,
                ) or getattr(original_error, "constraint_name", None)
                original_error = getattr(original_error, "__cause__", None)
            if constraint_name in {"ix_users_email_lower", "users_email_key"}:
                raise EmailAlreadyRegistered(email) from exc
            raise
        await self.session.refresh(model)
        return to_entity(model)

    async def get_by_email(self, email: str) -> User | None:
        """Return the user with the given email, or None if not found."""
        statement = select(UsersModel).where(UsersModel.email == email)
        model = await self.session.scalar(statement)
        if model is None:
            return None
        return to_entity(model)

    async def get(self, user_id: int) -> User | None:
        """Return the user with the given id, or None if not found."""
        model = await self.session.get(
            UsersModel,
            user_id,
            options=[_PROFILE_COLUMNS],
        )
        if model is None:
            return None
        return to_entity(model)

    async def get_for_access_session(self, access: AccessSession) -> User | None:
        model = await self.session.scalar(
            select(UsersModel)
            .where(UsersModel.id == access.user_id, _active_session(access))
            .options(_PROFILE_COLUMNS)
        )
        return to_entity(model) if model is not None else None

    async def get_profile_cache_version(self, access: AccessSession) -> UUID | None:
        return await self.session.scalar(
            select(UsersModel.profile_cache_version).where(
                UsersModel.id == access.user_id, _active_session(access)
            )
        )

    async def update(self, user_id: int, changes: UserChanges) -> None | User:
        """Update only the given fields and return the updated user."""
        if not changes:
            return await self.get(user_id)
        statement = (
            update(UsersModel)
            .where(UsersModel.id == user_id)
            .values(profile_cache_version=func.gen_random_uuid(), **changes)
            .returning(UsersModel)
        )
        result = await self.session.execute(statement)
        model = result.scalar_one_or_none()
        if model is None:
            return None

        user = to_entity(model)
        await self.session.commit()
        return user

    async def delete(self, user_id: int) -> bool:
        """Delete the user with one query. Return False if not found."""
        statement = (
            delete(UsersModel).where(UsersModel.id == user_id).returning(UsersModel.id)
        )
        result = await self.session.execute(statement)
        deleted_id = result.scalar_one_or_none()
        await self.session.commit()
        return deleted_id is not None

    async def get_credentials_by_email(self, email: str) -> UserCredentials | None:
        statement = select(UsersModel).where(UsersModel.email == email)
        model = await self.session.scalar(statement)

        if model is None:
            return None

        return UserCredentials(
            user=to_entity(model),
            hashed_password=model.hashed_password,
        )

    async def update_password_hash(self, user_id: int, hashed_password: str) -> None:
        """Update the stored password hash for the specified user."""
        statement = (
            update(UsersModel)
            .where(UsersModel.id == user_id)
            .values(hashed_password=hashed_password)
            .returning(UsersModel.id)
        )
        updated_user_id = await self.session.scalar(statement)

        if updated_user_id is None:
            raise UserNotFound(user_id)

        await self.session.flush()

    async def lock_current_password(self, user_id: int, expected_hash: str) -> bool:
        statement = (
            select(UsersModel.id)
            .where(
                UsersModel.id == user_id, UsersModel.hashed_password == expected_hash
            )
            .with_for_update(key_share=True)
        )
        return (await self.session.scalar(statement)) is not None

    async def get_password_hash(self, user_id: int) -> str | None:
        return await self.session.scalar(
            select(UsersModel.hashed_password).where(UsersModel.id == user_id)
        )
