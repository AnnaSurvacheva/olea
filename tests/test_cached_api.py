import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from auth.infrastructure.password_hasher import Argon2PasswordHasher
from auth.presentation.rate_limit import get_rate_limiter
from core.cache import CacheAside
from core.database import get_session
from core.dates import utc_now
from core.settings import get_settings
from main import create_app
from questions.infrastructure.models import QuestionModel
from tests.auth.conftest import (
    TEST_PASSWORD,
    authenticated_headers,
    unlimited_rate_limiter,
)
from tests.test_cache_aside import BufferStore
from users.infrastructure.models import UsersModel

NOW = datetime(2040, 6, 4, 23, 50, tzinfo=UTC)


@pytest.fixture
async def cached_api(session: AsyncSession):
    hasher = Argon2PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    owner = UsersModel(
        email="cache-owner@example.com",
        role="user",
        hashed_password=hasher.hash(TEST_PASSWORD),
    )
    other = UsersModel(email="cache-other@example.com", role="user")
    session.add_all([owner, other])
    await session.commit()
    settings = get_settings()
    app = create_app(settings)
    cache_store = BufferStore()
    app.state.cache = CacheAside(cache_store, wait_seconds=0.2, lock_seconds=3)
    sessions = async_sessionmaker(session.bind, expire_on_commit=False)

    async def db() -> AsyncIterator[AsyncSession]:
        async with sessions() as value:
            yield value

    owner_headers = await authenticated_headers(session, settings, owner)
    other_headers = await authenticated_headers(session, settings, other)

    app.dependency_overrides[get_session] = db
    app.dependency_overrides[get_rate_limiter] = unlimited_rate_limiter
    app.dependency_overrides[utc_now] = lambda: NOW
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http:
        yield http, owner_headers, other_headers, cache_store


@pytest.mark.integration
async def test_profile_revision_after_update_and_deletion_even_if_redis_is_down(
    cached_api, caplog: pytest.LogCaptureFixture
) -> None:
    http, owner, _, store = cached_api
    with caplog.at_level(logging.INFO, logger="core.cache"):
        first = await http.get("/users/me", headers=owner)
        assert first.status_code == 200
        assert (await http.get("/users/me", headers=owner)).json() == first.json()
        old_key = next(iter(store.values))
        assert ":profile:" in old_key
        store.available = False

        change = await http.patch(
            "/users/me",
            headers=owner,
            json={
                "display_name": "Renamed",
                "timezone": "Asia/Tokyo",
            },
        )
        assert change.status_code == 200

        store.available = True
        assert old_key in store.values
        fresh = await http.get("/users/me", headers=owner)
        assert fresh.json()["display_name"] == "Renamed"
        assert fresh.json()["timezone"] == "Asia/Tokyo"
        assert (await http.get("/users/me", headers=owner)).json() == fresh.json()
        assert len(store.values) == 2
        assert (
            await http.request(
                "DELETE", "/users/me", headers=owner, json={"password": TEST_PASSWORD}
            )
        ).status_code == 204
        assert (await http.get("/users/me", headers=owner)).status_code == 401
        assert list(store.values) == [old_key]
    assert "cache_hit kind=profile count=2" in caplog.text
    assert "cache_miss kind=profile count=2" in caplog.text
    assert "cache-owner" not in caplog.text


@pytest.mark.integration
async def test_question_cache_ttl_and_question_edit_invalidate(
    cached_api, session: AsyncSession
) -> None:
    http, owner, _, store = cached_api
    question = QuestionModel(for_day=NOW.date(), question="First question today?")
    session.add(question)
    await session.commit()
    first = await http.get("/questions/today", headers=owner)
    assert first.status_code == 200
    assert (await http.get("/questions/today", headers=owner)).json() == first.json()
    key = next(iter(store.values))
    assert f":question:{NOW.date()}:" in key
    assert 530 <= store.ttls[key] <= 600
    await session.execute(
        update(QuestionModel).values(question="Edited question today?")
    )
    await session.commit()
    next_response = await http.get("/questions/today", headers=owner)
    assert next_response.json()["question"] == "Edited question today?"
    assert len(store.values) == 2


@pytest.mark.integration
async def test_mood_aggregate_invalidates_all_periods_after_each_mutation(
    cached_api,
    caplog: pytest.LogCaptureFixture,
) -> None:
    http, owner, other, store = cached_api
    first = await http.post("/mood", json={"score": 2}, headers=owner)
    assert first.status_code == 201
    log_id = first.json()["id"]
    day = NOW.date().isoformat()
    periods = [
        {"start_date": day, "end_date": day},
        {"start_date": "2040-06-01", "end_date": "2040-06-30"},
    ]

    async def check(count: int, average: float | None) -> None:
        for period in periods:
            result = await http.get("/mood/aggregate", params=period, headers=owner)
            assert result.status_code == 200
            data = result.json()
            assert data["count"] == count
            assert data["average"] == average
            assert sum(data["distribution"].values()) == count

    with caplog.at_level(logging.INFO, logger="core.cache"):
        await check(1, 2)
        await check(1, 2)
        old_keys = set(store.values)
        assert len(old_keys) == 2
        store.available = False
        second = await http.post("/mood", json={"score": 5}, headers=owner)
        assert second.status_code == 201
        store.available = True
        await check(2, 3.5)
        assert old_keys < store.values.keys()
        for method in ("PATCH", "DELETE"):
            hidden = await http.request(
                method,
                f"/mood/{log_id}",
                headers=other,
                **({"json": {"score": 4}} if method == "PATCH" else {}),
            )
            assert hidden.status_code == 404
        patched = await http.patch(f"/mood/{log_id}", json={"score": 3}, headers=owner)
        assert patched.status_code == 200
        await check(2, 4)
        assert (await http.delete(f"/mood/{log_id}", headers=owner)).status_code == 204
        await check(1, 5)
        other_view = await http.get("/mood/aggregate", params=periods[0], headers=other)
        assert other_view.json()["count"] == 0
        assert other_view.json()["average"] is None
    assert "cache_hit kind=mood_aggregate count=2" in caplog.text
    reversed_period = {"start_date": "2040-06-05", "end_date": day}
    assert (
        await http.get("/mood/aggregate", params=reversed_period, headers=owner)
    ).status_code == 422
