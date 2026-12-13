from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.infrastructure.models import PasswordResetTokenModel, RefreshTokenModel
from auth.infrastructure.password_reset_token_service import (
    OpaquePasswordResetTokenService,
)
from auth.infrastructure.refresh_token_service import OpaqueRefreshTokenService
from core.settings import Settings
from core.task_dispatcher import TaskDispatchUnavailable
from infrastructure.tasks.email import (
    acknowledge_reset_delivery,
    issue_password_reset,
    pending_password_resets,
)
from tests.auth.conftest import (
    TEST_PASSWORD,
    RecordingPasswordResetEmailSender,
)
from users.infrastructure.models import UsersModel


async def _login(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    response = await client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.integration
async def test_register_normalizes_email_and_stores_only_argon2id_hash(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    response = await client.post(
        "/auth/register",
        json={"email": " Anna@Example.COM ", "password": TEST_PASSWORD},
    )

    assert response.status_code == 201
    assert response.json()["email"] == "anna@example.com"
    user = await session.scalar(
        select(UsersModel).where(UsersModel.email == "anna@example.com")
    )
    assert user is not None
    assert user.hashed_password is not None
    assert user.hashed_password.startswith("$argon2id$")
    assert user.hashed_password != TEST_PASSWORD


@pytest.mark.integration
async def test_register_rejects_case_insensitive_duplicate_email(
    client: AsyncClient,
) -> None:
    first = await client.post(
        "/auth/register",
        json={"email": "Anna@Example.com", "password": TEST_PASSWORD},
    )
    duplicate = await client.post(
        "/auth/register",
        json={"email": "anna@example.COM", "password": TEST_PASSWORD},
    )

    assert first.status_code == 201
    assert duplicate.status_code == 409


@pytest.mark.integration
@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("not-an-email", TEST_PASSWORD),
        ("new@example.com", "password"),
    ],
)
async def test_register_validation_errors_use_detail_array(
    client: AsyncClient,
    email: str,
    password: str,
) -> None:
    response = await client.post(
        "/auth/register",
        json={"email": email, "password": password},
    )

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert response.json()["detail"]


@pytest.mark.integration
async def test_login_issues_tokens_and_protects_user_profile(
    client: AsyncClient,
    make_user,
) -> None:
    user = await make_user()

    tokens = await _login(client, user.email, TEST_PASSWORD)
    profile = await client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )

    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert profile.status_code == 200
    assert profile.json()["email"] == user.email


@pytest.mark.integration
async def test_login_has_same_error_for_unknown_email_and_bad_password(
    client: AsyncClient,
    make_user,
    session: AsyncSession,
) -> None:
    user = await make_user()
    passwordless = UsersModel(email="passwordless@example.com", role="user")
    session.add(passwordless)
    await session.commit()
    unknown = await client.post(
        "/auth/login",
        json={"email": "missing@example.com", "password": TEST_PASSWORD},
    )
    wrong_password = await client.post(
        "/auth/login",
        json={"email": user.email, "password": "OtherPass2"},
    )
    no_password = await client.post(
        "/auth/login",
        json={"email": passwordless.email, "password": TEST_PASSWORD},
    )

    for response in (unknown, wrong_password, no_password):
        assert response.status_code == 401
        assert response.json() == {"detail": "Invalid email or password"}
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.headers["x-error-code"] == "invalid_credentials"
    assert await session.scalar(select(RefreshTokenModel.id).limit(1)) is None


@pytest.mark.integration
async def test_refresh_rotates_tokens_and_replay_revokes_the_family(
    client: AsyncClient,
    make_user,
    session: AsyncSession,
) -> None:
    user = await make_user()
    tokens = await _login(client, user.email, TEST_PASSWORD)
    independent = await _login(client, user.email, TEST_PASSWORD)
    old_refresh = tokens["refresh_token"]

    rotated = await client.post("/auth/refresh", json={"refresh_token": old_refresh})
    assert rotated.status_code == 200
    new_refresh = rotated.json()["refresh_token"]
    new_access = rotated.json()["access_token"]
    assert new_refresh != old_refresh
    assert new_access != tokens["access_token"]
    profile = await client.get(
        "/users/me", headers={"Authorization": f"Bearer {new_access}"}
    )
    assert profile.status_code == 200
    assert profile.json()["id"] == user.id

    old_replay = await client.post("/auth/refresh", json={"refresh_token": old_refresh})
    new_after_replay = await client.post(
        "/auth/refresh",
        json={"refresh_token": new_refresh},
    )
    assert old_replay.status_code == 401
    assert new_after_replay.status_code == 401
    assert (
        await client.get("/users/me", headers={"Authorization": f"Bearer {new_access}"})
    ).status_code == 401

    records = (
        await session.scalars(
            select(RefreshTokenModel).where(RefreshTokenModel.user_id == user.id)
        )
    ).all()
    token_hasher = OpaqueRefreshTokenService()
    old_hash, new_hash, independent_hash = (
        token_hasher.hash_token(token)
        for token in (old_refresh, new_refresh, independent["refresh_token"])
    )
    by_hash = {record.token_hash: record for record in records}
    assert by_hash.keys() == {old_hash, new_hash, independent_hash}
    assert by_hash[old_hash].replaced_by == by_hash[new_hash].jti
    assert by_hash[old_hash].family_id == by_hash[new_hash].family_id
    assert by_hash[old_hash].revoked_at is not None
    assert by_hash[new_hash].revoked_at is not None
    assert by_hash[independent_hash].revoked_at is None
    untouched = await client.post(
        "/auth/refresh", json={"refresh_token": independent["refresh_token"]}
    )
    assert untouched.status_code == 200


@pytest.mark.integration
async def test_logout_revokes_refresh_token_and_is_idempotent(
    client: AsyncClient,
    make_user,
) -> None:
    user = await make_user()
    tokens = await _login(client, user.email, TEST_PASSWORD)
    refresh = tokens["refresh_token"]

    first = await client.post("/auth/logout", json={"refresh_token": refresh})
    second = await client.post("/auth/logout", json={"refresh_token": refresh})
    after_logout = await client.post("/auth/refresh", json={"refresh_token": refresh})

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == {"detail": "Logged out"}
    assert after_logout.status_code == 401
    assert (
        await client.get(
            "/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
        )
    ).status_code == 401


@pytest.mark.integration
async def test_password_reset_request_is_enumeration_safe_and_stores_only_hash(
    client: AsyncClient,
    make_user,
    session: AsyncSession,
    reset_email_sender: RecordingPasswordResetEmailSender,
) -> None:
    user = await make_user()
    known = await client.post(
        "/auth/password-reset/request",
        json={"email": user.email},
    )
    unknown = await client.post(
        "/auth/password-reset/request",
        json={"email": "missing@example.com"},
    )

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(reset_email_sender.messages) == 1
    recipient, reset_url = reset_email_sender.messages[0]
    assert recipient == user.email
    reset_token = parse_qs(urlsplit(reset_url).query)["token"][0]
    stored = await session.scalar(
        select(PasswordResetTokenModel).where(
            PasswordResetTokenModel.user_id == user.id
        )
    )
    assert stored is not None
    assert stored.token_hash == OpaquePasswordResetTokenService.hash_token(reset_token)
    assert stored.token_hash != reset_token


@pytest.mark.integration
async def test_password_reset_token_is_one_time_and_updates_password(
    client: AsyncClient,
    make_user,
    reset_email_sender: RecordingPasswordResetEmailSender,
) -> None:
    user = await make_user()
    email = user.email
    first_session = await _login(client, email, TEST_PASSWORD)
    second_session = await _login(client, email, TEST_PASSWORD)
    await client.post(
        "/auth/password-reset/request",
        json={"email": email},
    )
    reset_url = reset_email_sender.messages[0][1]
    reset_token = parse_qs(urlsplit(reset_url).query)["token"][0]
    reset = {
        "token": reset_token,
        "new_password": "NewSecurePass2",
    }

    first = await client.post("/auth/password-reset/confirm", json=reset)
    repeated = await client.post("/auth/password-reset/confirm", json=reset)
    old_password = await client.post(
        "/auth/login",
        json={"email": email, "password": TEST_PASSWORD},
    )
    new_password = await client.post(
        "/auth/login",
        json={"email": email, "password": "NewSecurePass2"},
    )

    assert first.status_code == 200
    assert repeated.status_code == 401
    assert old_password.status_code == 401
    assert new_password.status_code == 200
    for tokens in (first_session, second_session):
        refresh = await client.post(
            "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert refresh.status_code == 401
        assert (
            await client.get(
                "/users/me",
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
        ).status_code == 401


@pytest.mark.integration
async def test_prior_reset_link_remains_valid_until_a_password_is_changed(
    client: AsyncClient,
    make_user,
    reset_email_sender: RecordingPasswordResetEmailSender,
) -> None:
    user = await make_user()
    for _ in range(2):
        response = await client.post(
            "/auth/password-reset/request",
            json={"email": user.email},
        )
        assert response.status_code == 202
    old_token, new_token = [
        parse_qs(urlsplit(message[1]).query)["token"][0]
        for message in reset_email_sender.messages
    ]

    old_result = await client.post(
        "/auth/password-reset/confirm",
        json={"token": old_token, "new_password": "NewSecurePass2"},
    )
    new_result = await client.post(
        "/auth/password-reset/confirm",
        json={"token": new_token, "new_password": "NewSecurePass2"},
    )

    assert old_result.status_code == 200
    assert new_result.status_code == 401


@pytest.mark.integration
async def test_reset_can_be_recovered_after_broker_outage(
    client: AsyncClient,
    auth_app: FastAPI,
    auth_settings: Settings,
    session: AsyncSession,
    make_user,
    frozen_time,
) -> None:
    start = datetime(2030, 1, 1, tzinfo=UTC)
    frozen_time(start)
    user = await make_user()
    auth_app.state.task_dispatcher.dispatch.side_effect = TaskDispatchUnavailable

    response = await client.post(
        "/auth/password-reset/request", json={"email": user.email}
    )
    assert response.status_code == 202
    assert "will be sent" in response.json()["detail"]
    assert await pending_password_resets(session, auth_settings) == []

    frozen_time(start + timedelta(seconds=31))
    [(user_id, request_id, requested_at)] = await pending_password_resets(
        session, auth_settings
    )
    assert requested_at == start
    first = await issue_password_reset(session, auth_settings, user_id, request_id)
    retry = await issue_password_reset(session, auth_settings, user_id, request_id)
    assert first is not None and retry == first
    assert len((await session.scalars(select(PasswordResetTokenModel))).all()) == 1
    await acknowledge_reset_delivery(session, user_id, request_id)
    assert await pending_password_resets(session, auth_settings) == []


@pytest.mark.integration
async def test_unknown_and_weak_password_reset_requests_are_rejected_safely(
    client: AsyncClient,
    make_user,
    reset_email_sender: RecordingPasswordResetEmailSender,
) -> None:
    unknown = await client.post(
        "/auth/password-reset/confirm",
        json={"token": "unknown-reset-token", "new_password": "NewSecurePass2"},
    )
    user = await make_user()
    await client.post("/auth/password-reset/request", json={"email": user.email})
    reset_token = parse_qs(urlsplit(reset_email_sender.messages[0][1]).query)["token"][
        0
    ]
    weak = await client.post(
        "/auth/password-reset/confirm",
        json={"token": reset_token, "new_password": "password"},
    )
    valid = await client.post(
        "/auth/password-reset/confirm",
        json={"token": reset_token, "new_password": "NewSecurePass2"},
    )

    assert unknown.status_code == 401
    assert weak.status_code == 422
    assert isinstance(weak.json()["detail"], list)
    assert valid.status_code == 200


@pytest.mark.integration
async def test_expired_password_reset_token_is_rejected(
    client: AsyncClient,
    make_user,
    reset_email_sender: RecordingPasswordResetEmailSender,
    frozen_time,
    auth_settings: Settings,
    session: AsyncSession,
) -> None:
    requested_at = datetime(2030, 1, 1, tzinfo=UTC)
    frozen_time(requested_at)
    user = await make_user()
    email = user.email
    await client.post("/auth/password-reset/request", json={"email": user.email})
    token = parse_qs(urlsplit(reset_email_sender.messages[0][1]).query)["token"][0]
    frozen_time(
        requested_at + timedelta(minutes=auth_settings.password_reset_token_ttl_minutes)
    )

    response = await client.post(
        "/auth/password-reset/confirm",
        json={"token": token, "new_password": "NewSecurePass2"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid password reset token"}
    stored = await session.scalar(
        select(PasswordResetTokenModel).where(
            PasswordResetTokenModel.token_hash
            == OpaquePasswordResetTokenService.hash_token(token)
        )
    )
    assert stored is not None
    assert stored.consumed_at is None
    await _login(client, email, TEST_PASSWORD)
