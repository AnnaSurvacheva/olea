import hmac
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from auth.domain.telegram import InvalidTelegramData, verify_telegram_data
from core.settings import Settings
from tests.auth.conftest import TEST_PASSWORD
from tests.auth.test_auth_api import _login

BOT_TOKEN = "123456:an-isolated-test-bot-token"
TELEGRAM_ID = 3_500_000_001


def launch_data(
    now: datetime, user_id: int = TELEGRAM_ID, *, launch_id: str | None = None
) -> str:
    fields = {
        "auth_date": str(int(now.timestamp())),
        "user": json.dumps({"id": user_id, "first_name": "Ari"}),
    }
    if launch_id:
        fields["query_id"] = launch_id
    payload = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.digest(b"WebAppData", BOT_TOKEN.encode(), "sha256")
    return urlencode(
        {**fields, "hash": hmac.digest(secret, payload.encode(), "sha256").hex()}
    )


def test_launch_data_rejects_modification_duplicates_and_stale_signatures() -> None:
    now = datetime.now(UTC)
    data = launch_data(now)
    identity = verify_telegram_data(data, BOT_TOKEN, now, 300)
    assert identity.user_id == TELEGRAM_ID
    for invalid in (
        data.replace(str(TELEGRAM_ID), "1"),
        data + "&auth_date=1",
        launch_data(now - timedelta(minutes=6)),
        launch_data(now + timedelta(minutes=1)),
    ):
        with pytest.raises(InvalidTelegramData):
            verify_telegram_data(invalid, BOT_TOKEN, now, 300)


@pytest.mark.integration
async def test_linked_telegram_launch_is_consumed_once(
    auth_settings: Settings, client: AsyncClient, make_user
) -> None:
    first_user = await make_user(email="first@example.com")
    other_user = await make_user(email="other@example.com")
    auth_settings.telegram_bot_token = SecretStr(BOT_TOKEN)
    now = datetime.now(UTC)
    launch = {"init_data": launch_data(now - timedelta(seconds=1))}
    link_body = {**launch, "password": TEST_PASSWORD}
    fresh_launch = {"init_data": launch_data(now, launch_id="first-launch")}
    link_path = "/auth/telegram/link"
    sign_in_path = "/auth/telegram/login"
    first_token = (await _login(client, first_user.email, TEST_PASSWORD))[
        "access_token"
    ]
    other_token = (await _login(client, other_user.email, TEST_PASSWORD))[
        "access_token"
    ]
    first_headers = {"Authorization": f"Bearer {first_token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}

    assert (await client.post(sign_in_path, json=launch)).status_code == 404
    assert (await client.post(link_path, json=link_body)).status_code == 401
    assert (
        await client.post(link_path, headers=first_headers, json=launch)
    ).status_code == 422
    assert (await client.post(link_path, headers=first_headers, json=link_body)).json()[
        "linked"
    ]
    assert (
        await client.post(link_path, headers=other_headers, json=link_body)
    ).status_code == 409
    assert (await client.post(sign_in_path, json=launch)).status_code == 409
    login = await client.post(sign_in_path, json=fresh_launch)
    assert login.status_code == 200
    profile = await client.get(
        "/users/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"}
    )
    assert profile.json()["email"] == first_user.email
    assert (await client.post(sign_in_path, json=fresh_launch)).status_code == 409
    next_launch = {"init_data": launch_data(now, launch_id="same-second-launch")}
    assert (await client.post(sign_in_path, json=next_launch)).status_code == 200
    refreshed = await client.post(
        "/auth/refresh", json={"refresh_token": login.json()["refresh_token"]}
    )
    assert refreshed.status_code == 200
    telegram_headers = {"Authorization": f"Bearer {refreshed.json()['access_token']}"}
    wrong = await client.request(
        "DELETE", link_path, headers=first_headers, json={"password": "OtherPassword2"}
    )
    assert wrong.status_code == 403
    disconnected = await client.request(
        "DELETE", link_path, headers=first_headers, json={"password": TEST_PASSWORD}
    )
    assert not disconnected.json()["linked"]
    assert (await client.post(sign_in_path, json=fresh_launch)).status_code == 404
    assert (await client.get("/users/me", headers=telegram_headers)).status_code == 401
    assert (
        await client.post(
            "/auth/refresh", json={"refresh_token": refreshed.json()["refresh_token"]}
        )
    ).status_code == 401
    assert (await client.get("/users/me", headers=first_headers)).status_code == 200

    replay = await client.post(
        link_path,
        headers=other_headers,
        json={**fresh_launch, "password": TEST_PASSWORD},
    )
    assert replay.status_code == 409
    assert replay.headers["x-error-code"] == "telegram_launch_consumed"
    relink = await client.post(
        link_path,
        headers=other_headers,
        json={
            "init_data": launch_data(now, launch_id="new-link"),
            "password": TEST_PASSWORD,
        },
    )
    assert relink.status_code == 200
    assert (await client.post(sign_in_path, json=fresh_launch)).status_code == 409
