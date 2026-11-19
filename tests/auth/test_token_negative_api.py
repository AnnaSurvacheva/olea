import base64
import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx import AsyncClient

from tests.auth.conftest import TEST_PASSWORD


async def _get_access_token(client: AsyncClient, email: str) -> str:
    response = await client.post(
        "/auth/login",
        json={"email": email, "password": TEST_PASSWORD},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


@pytest.mark.integration
async def test_expired_access_token_is_unauthorized(
    client: AsyncClient,
    make_user,
    frozen_time,
) -> None:
    frozen_time(datetime(2030, 1, 1, tzinfo=UTC))
    user = await make_user()
    token = await _get_access_token(client, user.email)
    frozen_time(datetime(2030, 1, 1, 0, 2, tzinfo=UTC))

    response = await client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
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
    header, payload, signature = token.split(".")

    if tamper == "signature":
        replacement = "A" if signature[-1] != "A" else "B"
        token = f"{header}.{payload}.{signature[:-1]}{replacement}"
    else:
        decoded = json.loads(base64.urlsafe_b64decode(payload + "=="))
        decoded["sub"] = str(int(decoded["sub"]) + 100)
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
    auth_settings,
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
    auth_settings,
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
        "untrusted-key-for-algorithm-substitution-test-which-is-more-than-64-characters",
        algorithm="HS512",
    )

    response = await client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
