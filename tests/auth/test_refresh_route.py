from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from core.settings import Settings
from tests.auth.conftest import TEST_PASSWORD


@pytest.mark.integration
async def test_refresh_failures_have_identical_unauthorized_responses(
    client: AsyncClient,
    make_user,
    auth_settings: Settings,
    frozen_time,
) -> None:
    """Exercise issue, rotation, logout and expiration through the ASGI app."""
    issued_at = datetime(2030, 1, 1, tzinfo=UTC)
    frozen_time(issued_at)
    user = await make_user()

    async def issue_refresh() -> str:
        response = await client.post(
            "/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
        )
        assert response.status_code == 200
        return response.json()["refresh_token"]

    revoked = await issue_refresh()
    expiring = await issue_refresh()
    rotatable = await issue_refresh()
    logout = await client.post("/auth/logout", json={"refresh_token": revoked})
    assert logout.status_code == 200

    expires_at = issued_at + timedelta(days=auth_settings.refresh_token_ttl_days)
    frozen_time(expires_at - timedelta(seconds=1))
    rotation = await client.post("/auth/refresh", json={"refresh_token": rotatable})
    assert rotation.status_code == 200

    frozen_time(expires_at)
    for token in ("unissued-refresh-token", expiring, revoked):
        response = await client.post("/auth/refresh", json={"refresh_token": token})
        assert response.status_code == 401
        assert response.json() == {"detail": "Invalid refresh token"}
        assert response.headers["www-authenticate"] == "Bearer"
