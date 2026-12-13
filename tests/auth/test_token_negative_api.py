import base64
import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx import AsyncClient

from core.settings import Settings
from tests.auth.conftest import TEST_PASSWORD


async def _get_access_token(client: AsyncClient, email: str) -> str:
    response = await client.post(
        "/auth/login",
        json={"email": email, "password": TEST_PASSWORD},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


@pytest.mark.integration
async def test_profile_rejects_missing_bearer_and_valid_token_for_removed_user(
    client: AsyncClient, make_user
) -> None:
    anonymous = await client.get("/users/me")
    user = await make_user()
    token = await _get_access_token(client, user.email)
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/users/me", headers=headers)).status_code == 200
    assert (await client.delete("/users/me", headers=headers)).status_code == 422
    wrong_password = await client.request(
        "DELETE", "/users/me", headers=headers, json={"password": "OtherPassword2"}
    )
    assert wrong_password.status_code == 403
    assert (await client.get("/users/me", headers=headers)).status_code == 200
    confirmed = await client.request(
        "DELETE", "/users/me", headers=headers, json={"password": TEST_PASSWORD}
    )
    assert confirmed.status_code == 204

    removed = await client.get("/users/me", headers=headers)
    assert anonymous.status_code == removed.status_code == 401
    assert anonymous.json() == removed.json()
    assert anonymous.headers["www-authenticate"] == "Bearer"
    assert removed.headers["www-authenticate"] == "Bearer"


@pytest.mark.integration
async def test_expired_access_token_is_unauthorized(
    client: AsyncClient,
    auth_settings: Settings,
    make_user,
    frozen_time,
) -> None:
    issued_at = datetime(2030, 1, 1, tzinfo=UTC)
    frozen_time(issued_at)
    user = await make_user()
    token = await _get_access_token(client, user.email)
    headers = {"Authorization": f"Bearer {token}"}
    expires_at = issued_at + timedelta(minutes=auth_settings.access_token_ttl_minutes)
    frozen_time(expires_at - timedelta(seconds=1))
    assert (await client.get("/users/me", headers=headers)).status_code == 200
    frozen_time(expires_at)
    response = await client.get(
        "/users/me",
        headers=headers,
    )

    assert response.status_code == 401


@pytest.mark.integration
@pytest.mark.parametrize("tamper", ["signature", "payload"])
async def test_tampered_access_tokens_are_unauthorized(
    client: AsyncClient,
    make_user,
    tamper: str,
) -> None:
    user = await make_user()
    token = await _get_access_token(client, user.email)
    assert (
        await client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 200
    header, payload, signature = token.split(".")

    if tamper == "signature":
        replacement = "A" if signature[0] != "A" else "B"
        token = f"{header}.{payload}.{replacement}{signature[1:]}"
    else:
        decoded = json.loads(base64.urlsafe_b64decode(payload + "=="))
        # Keep the account and required claims valid so only integrity can fail.
        decoded["test_marker"] = "changed"
        changed_payload = (
            base64.urlsafe_b64encode(
                json.dumps(decoded, separators=(",", ":")).encode()
            )
            .rstrip(b"=")
            .decode()
        )
        token = f"{header}.{changed_payload}.{signature}"

    response = await client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401


@pytest.mark.integration
async def test_unsigned_access_token_is_unauthorized(
    client: AsyncClient,
    make_user,
    auth_settings: Settings,
) -> None:
    user = await make_user()
    token = jwt.encode(
        {
            "sub": str(user.id),
            "iss": auth_settings.jwt_issuer,
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=1),
            "jti": "unsigned-api-token",
            "typ": "access",
        },
        key="",
        algorithm="none",
    )

    response = await client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


@pytest.mark.integration
async def test_algorithm_substitution_is_unauthorized(
    client: AsyncClient,
    make_user,
    auth_settings: Settings,
) -> None:
    user = await make_user()
    token = jwt.encode(
        {
            "sub": str(user.id),
            "iss": auth_settings.jwt_issuer,
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=1),
            "jti": "substituted-algorithm-token",
            "typ": "access",
        },
        auth_settings.jwt_secret_key.get_secret_value(),
        algorithm="HS512",
    )

    response = await client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
