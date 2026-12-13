"""HTTP endpoints for the current user's profile."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from auth.domain.entities.access_session import AccessSession
from auth.presentation.reauthentication import PasswordConfirmation, Reauthenticate
from core.cache import PREFIX, Cache
from core.database import get_session
from core.http_exceptions import unauthorized_credentials
from core.settings import Settings, get_settings
from infrastructure.redis.cache import get_cache
from users.domain.entities.user import User
from users.domain.exceptions import UserNotFound
from users.infrastructure.repositories.user_repository import SqlAlchemyUserRepository
from users.presentation.dependencies import (
    get_access_session,
    get_current_user,
    get_delete_account,
    get_update_profile,
)
from users.presentation.schemas.user import UpdateProfileRequest, UserProfileResponse
from users.use_cases.delete_account import DeleteAccount
from users.use_cases.get_profile import GetProfile
from users.use_cases.update_profile import UpdateProfile

router = APIRouter(prefix="/users", tags=["Users"])

CurrentUser = Annotated[User, Depends(get_current_user)]
ProfileCache = Annotated[Cache, Depends(get_cache)]


def profile_key(user_id: int, version: UUID) -> str:
    return f"{PREFIX}:user:{user_id}:profile:{version.hex}"


@router.get("/me", response_model=UserProfileResponse)
async def get_me(
    access: Annotated[AccessSession, Depends(get_access_session)],
    session: Annotated[AsyncSession, Depends(get_session)],
    cache: ProfileCache,
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserProfileResponse:
    repository = SqlAlchemyUserRepository(session)
    version = await repository.get_profile_cache_version(access)
    if version is None:
        raise unauthorized_credentials()
    await session.rollback()

    async def load() -> UserProfileResponse:
        try:
            user = await GetProfile(repository).execute(access.user_id)
        except UserNotFound as exc:
            raise unauthorized_credentials() from exc
        return UserProfileResponse.model_validate(user)

    return await cache.get_or_load(
        profile_key(access.user_id, version),
        load,
        settings.cache_profile_ttl_seconds,
        kind="profile",
        model=UserProfileResponse,
    )


@router.patch("/me", response_model=UserProfileResponse)
async def update_me(
    body: UpdateProfileRequest,
    current_user: CurrentUser,
    use_case: Annotated[UpdateProfile, Depends(get_update_profile)],
    cache: ProfileCache,
) -> UserProfileResponse:
    changes = body.model_dump(exclude_unset=True)
    user = await use_case.execute(current_user.id, changes)  # type: ignore[arg-type]
    old_version = current_user.profile_cache_version
    if old_version is not None and old_version != user.profile_cache_version:
        await cache.discard(profile_key(current_user.id, old_version))
    return UserProfileResponse.model_validate(user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(
    current_user: CurrentUser,
    body: PasswordConfirmation,
    reauthenticate: Reauthenticate,
    use_case: Annotated[DeleteAccount, Depends(get_delete_account)],
    cache: ProfileCache,
) -> None:
    await reauthenticate(body.password)
    # With the account row gone, none of its profile or mood keys can be accessed.
    await use_case.execute(current_user.id)
    if current_user.profile_cache_version is not None:
        await cache.discard(
            profile_key(current_user.id, current_user.profile_cache_version)
        )
