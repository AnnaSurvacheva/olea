from asyncio import gather, timeout
from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from auth.infrastructure.password_hasher import Argon2PasswordHasher
from auth.presentation.rate_limit import get_rate_limiter
from core.database import get_session
from core.dates import utc_now
from core.settings import get_settings
from entries.infrastructure.models import EntryModel, EntryRequestModel
from main import create_app
from mood.infrastructure.models import MoodLogModel
from questions.infrastructure.models import QuestionModel
from tests.auth.conftest import (
    TEST_PASSWORD,
    authenticated_headers,
    unlimited_rate_limiter,
)
from users.infrastructure.models import UsersModel

START = datetime(2030, 7, 15, 5, tzinfo=UTC)
FIRST_DAY = date(2030, 7, 15)
SECOND_DAY = date(2030, 7, 16)


@pytest.fixture
async def journal_api(
    session: AsyncSession,
) -> AsyncIterator[
    tuple[AsyncClient, dict[str, str], dict[str, str], Callable[[datetime], None]]
]:
    hasher = Argon2PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    owner = UsersModel(
        email="owner@example.com",
        role="user",
        timezone="Asia/Tokyo",
        hashed_password=hasher.hash(TEST_PASSWORD),
    )
    other = UsersModel(email="other@example.com", role="user", timezone="UTC")
    session.add_all([owner, other])
    await session.commit()

    settings = get_settings()
    app = create_app(settings)
    sessions = async_sessionmaker(session.bind, expire_on_commit=False)
    now = START

    def set_time(value: datetime) -> None:
        nonlocal now
        now = value

    async def request_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as scoped_session:
            yield scoped_session

    owner_headers = await authenticated_headers(session, settings, owner)
    other_headers = await authenticated_headers(session, settings, other)

    app.dependency_overrides[get_session] = request_session
    app.dependency_overrides[get_rate_limiter] = unlimited_rate_limiter
    app.dependency_overrides[utc_now] = lambda: now
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, owner_headers, other_headers, set_time


@pytest.fixture
async def daily_questions(session: AsyncSession) -> tuple[QuestionModel, QuestionModel]:
    first = QuestionModel(question="What made today meaningful?", for_day=FIRST_DAY)
    second = QuestionModel(
        question="What would you do differently?", for_day=SECOND_DAY
    )
    session.add_all([first, second])
    await session.commit()
    return first, second


@pytest.mark.integration
async def test_question_today_is_stable_until_users_local_midnight(
    journal_api, daily_questions
) -> None:
    client, owner, other, set_time = journal_api
    first, second = daily_questions

    async def question(headers: dict[str, str]) -> int:
        response = await client.get("/questions/today", headers=headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        return response.json()["id"]

    assert await question(owner) == first.id
    tokyo_midnight = datetime(2030, 7, 15, 15, tzinfo=UTC)
    set_time(tokyo_midnight - timedelta(seconds=1))
    assert await question(owner) == first.id
    set_time(tokyo_midnight)
    assert await question(owner) == second.id
    assert await question(other) == first.id


@pytest.mark.integration
async def test_missing_question_is_404_and_does_not_reserve_idempotency_key(
    journal_api, session: AsyncSession
) -> None:
    client, owner, _, _ = journal_api
    headers = {**owner, "Idempotency-Key": "missing-question"}
    question = await client.get("/questions/today", headers=owner)
    failed = await client.post("/entries", headers=headers, json={"text": "A thought"})
    assert question.status_code == failed.status_code == 404
    assert (
        question.json()
        == failed.json()
        == {"detail": "На сегодня вопрос не запланирован"}
    )
    assert (
        await session.scalar(select(func.count()).select_from(EntryRequestModel)) == 0
    )
    session.add(QuestionModel(question="How did today go?", for_day=FIRST_DAY))
    await session.commit()
    retried = await client.post("/entries", headers=headers, json={"text": "A thought"})
    assert retried.status_code == 201


@pytest.mark.integration
async def test_entry_crud_uses_today_question_and_never_trusts_a_body_owner(
    journal_api, daily_questions
) -> None:
    client, owner, other, set_time = journal_api
    first, second = daily_questions
    body = {"text": "My journal"}
    assert (await client.post("/entries", json=body)).status_code == 401
    for extra in ({"user_id": 1}, {"question_id": second.id}):
        response = await client.post("/entries", headers=owner, json={**body, **extra})
        assert response.status_code == 422
    created = await client.post("/entries", headers=owner, json=body)
    assert created.status_code == 201
    assert created.headers["cache-control"] == "no-store"
    entry = created.json()
    assert entry["text"] == body["text"]
    assert entry["question_id"] == first.id
    path = f"/entries/{entry['id']}"
    assert (await client.get(path, headers=owner)).json() == entry

    # The next local day cannot change the question attached at creation.
    set_time(datetime(2030, 7, 15, 15, tzinfo=UTC))
    changed = await client.patch(path, headers=owner, json={"text": "Updated journal"})
    assert changed.status_code == 200
    assert changed.json()["question_id"] == first.id
    assert changed.json()["created_at"] == entry["created_at"]
    assert changed.json()["updated_at"] != entry["updated_at"]
    body_owner = await client.patch(path, headers=owner, json={**body, "user_id": 1})
    assert body_owner.status_code == 422

    for method, kwargs in (
        ("GET", {}),
        ("PATCH", {"json": {"text": "Attempt from another user"}}),
        ("DELETE", {}),
    ):
        hidden = await client.request(method, path, headers=other, **kwargs)
        missing = await client.request(
            method, "/entries/2147483647", headers=other, **kwargs
        )
        assert hidden.status_code == missing.status_code == 404
        assert hidden.json() == missing.json() == {"detail": "Entry not found"}

    assert (await client.get("/entries", headers=other)).json()["items"] == []
    assert (await client.get(path, headers=owner)).json() == changed.json()
    assert (await client.delete(path, headers=owner)).status_code == 204
    assert (await client.get(path, headers=owner)).status_code == 404


@pytest.mark.integration
async def test_entry_search_matches_phrases_in_own_entries_and_tracks_updates(
    journal_api, daily_questions
) -> None:
    client, owner, other, _ = journal_api
    for headers, text in (
        (owner, "Сегодня тихий зимний вечер."),
        (owner, "Вечер зимний и тихий."),
        (other, "Мой зимний вечер."),
    ):
        response = await client.post("/entries", headers=headers, json={"text": text})
        assert response.status_code == 201
    phrase = {"q": '"ЗИМНИЙ ВЕЧЕР"'}
    response = await client.get("/entries", headers=owner, params=phrase)
    assert response.status_code == 200
    matches = response.json()["items"]
    assert [item["text"] for item in matches] == ["Сегодня тихий зимний вечер."]
    edited = await client.patch(
        f"/entries/{matches[0]['id']}",
        headers=owner,
        json={"text": "A quiet summer evening."},
    )
    assert edited.status_code == 200
    assert (await client.get("/entries", headers=owner, params=phrase)).json()[
        "items"
    ] == []
    english = await client.get("/entries", headers=owner, params={"q": "summer"})
    assert [item["id"] for item in english.json()["items"]] == [matches[0]["id"]]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("path", "body"),
    [("/entries", {"text": "Read in one query"}), ("/mood", {"score": 4})],
)
async def test_list_query_count_is_constant_and_omits_unused_columns(
    journal_api,
    daily_questions,
    session: AsyncSession,
    path: str,
    body: dict[str, str | int],
) -> None:
    client, owner, _, _ = journal_api
    for _ in range(25):
        assert (await client.post(path, headers=owner, json=body)).status_code == 201

    engine = session.bind
    assert isinstance(engine, AsyncEngine)
    statements: list[str] = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    previous_echo = engine.echo
    # The test database has synthetic values and the production engine hides binds.
    engine.echo = True
    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        for limit in (1, 25):
            statements.clear()
            response = await client.get(path, headers=owner, params={"limit": limit})
            assert response.status_code == 200
            assert len(response.json()["items"]) == limit
            assert len(statements) == 2, statements
            assert "users.hashed_password" not in statements[0]
            projection = statements[1].split("FROM", 1)[0]
            assert "user_id" not in projection
            assert "search_vector" not in projection
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)
        engine.echo = previous_echo


async def collect_ids(
    client: AsyncClient, path: str, headers: dict[str, str]
) -> list[int]:
    params: dict[str, int | str] = {"limit": 2}
    ids: list[int] = []
    cursors: set[str] = set()
    for _ in range(10):
        response = await client.get(path, headers=headers, params=params)
        assert response.status_code == 200
        page = response.json()
        assert 1 <= len(page["items"]) <= 2
        ids.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return ids
        assert cursor not in cursors
        cursors.add(cursor)
        params["cursor"] = cursor
    pytest.fail("Pagination never terminated")


@pytest.mark.integration
@pytest.mark.parametrize(
    ("path", "body"),
    [("/entries", {"text": "Same timestamp"}), ("/mood", {"score": 4})],
)
async def test_journal_keyset_visits_all_rows_with_identical_created_at(
    journal_api, daily_questions, path: str, body: dict[str, str | int]
) -> None:
    client, owner, other, _ = journal_api
    expected: list[int] = []
    times: set[str] = set()
    for _ in range(5):
        response = await client.post(path, headers=owner, json=body)
        assert response.status_code == 201
        expected.append(response.json()["id"])
        times.add(response.json()["created_at"])
    assert len(times) == 1
    assert (await client.post(path, headers=other, json=body)).status_code == 201
    assert await collect_ids(client, path, owner) == expected[::-1]
    for params in ({"cursor": "invalid!"}, {"cursor": ""}, {"limit": 101}):
        assert (await client.get(path, headers=owner, params=params)).status_code == 422


@pytest.mark.integration
async def test_idempotency_key_replays_original_response_even_after_edit_and_day_change(
    journal_api, daily_questions, session: AsyncSession
) -> None:
    client, owner, other, set_time = journal_api
    headers = {**owner, "Idempotency-Key": "mobile:save-1"}
    body = {"text": "Original journal"}
    original = await client.post("/entries", headers=headers, json=body)
    assert original.status_code == 201
    assert (await client.post("/entries", headers=headers, json=body)).json() == (
        original.json()
    )
    path = f"/entries/{original.json()['id']}"
    assert (
        await client.patch(path, headers=owner, json={"text": "Edited"})
    ).status_code == 200

    set_time(START + timedelta(days=10))  # No question is scheduled for this day.
    replay = await client.post("/entries", headers=headers, json=body)
    assert replay.status_code == 201
    assert replay.json() == original.json()
    conflict = await client.post(
        "/entries", headers=headers, json={"text": "Different"}
    )
    assert conflict.status_code == 422
    assert (await client.get(path, headers=owner)).json()["text"] == "Edited"
    assert await session.scalar(select(func.count()).select_from(EntryModel)) == 1
    set_time(START)
    other_headers = {**other, "Idempotency-Key": headers["Idempotency-Key"]}
    separate = await client.post("/entries", headers=other_headers, json=body)
    assert separate.status_code == 201
    assert separate.json()["id"] != original.json()["id"]


@pytest.mark.integration
@pytest.mark.parametrize("same_body", [True, False])
async def test_concurrent_entry_requests_create_one_row(
    journal_api, daily_questions, session: AsyncSession, same_body: bool
) -> None:
    client, owner, _, _ = journal_api
    headers = {**owner, "Idempotency-Key": "concurrent-save"}
    async with timeout(10):
        first, second = await gather(
            client.post("/entries", headers=headers, json={"text": "First request"}),
            client.post(
                "/entries",
                headers=headers,
                json={"text": "First request" if same_body else "Second request"},
            ),
        )
    if same_body:
        assert first.status_code == second.status_code == 201
        assert first.json() == second.json()
    else:
        assert sorted((first.status_code, second.status_code)) == [201, 422]
    assert await session.scalar(select(func.count()).select_from(EntryModel)) == 1
    assert (
        await session.scalar(select(func.count()).select_from(EntryRequestModel)) == 1
    )


@pytest.mark.integration
async def test_entry_payload_and_search_limits(journal_api, daily_questions) -> None:
    client, owner, _, _ = journal_api
    for text in ("", "   ", "x" * 10_001, "before\x00after"):
        assert (
            await client.post("/entries", headers=owner, json={"text": text})
        ).status_code == 422
    response = await client.post(
        "/entries", headers={**owner, "Idempotency-Key": "bad key"}, json={"text": "OK"}
    )
    assert response.status_code == 422
    assert (
        await client.get("/entries", headers=owner, params={"q": "x" * 201})
    ).status_code == 422


@pytest.mark.integration
async def test_mood_uses_local_day_and_inclusive_date_filter(journal_api) -> None:
    client, owner, other, set_time = journal_api
    assert (await client.get("/mood")).status_code == 401
    first = await client.post("/mood", headers=owner, json={"score": 1})
    set_time(datetime(2030, 7, 15, 15, tzinfo=UTC))
    second = await client.post("/mood", headers=owner, json={"score": 5})
    another = await client.post("/mood", headers=other, json={"score": 3})
    assert first.status_code == second.status_code == another.status_code == 201
    assert first.json()["day"] == another.json()["day"] == FIRST_DAY.isoformat()
    assert second.json()["day"] == SECOND_DAY.isoformat()
    params = {"start_date": SECOND_DAY.isoformat(), "end_date": SECOND_DAY.isoformat()}
    filtered = await client.get("/mood", headers=owner, params=params)
    assert filtered.status_code == 200
    assert filtered.headers["cache-control"] == "no-store"
    assert filtered.json() == {"items": [second.json()], "next_cursor": None}
    assert (
        await client.get(
            "/mood",
            headers=owner,
            params={
                "start_date": SECOND_DAY.isoformat(),
                "end_date": FIRST_DAY.isoformat(),
            },
        )
    ).status_code == 422
    for payload in (
        {"score": 0},
        {"score": 6},
        {"score": True},
        {"score": "4"},
        {"score": 3, "user_id": 1},
    ):
        assert (
            await client.post("/mood", headers=owner, json=payload)
        ).status_code == 422


@pytest.mark.integration
async def test_delete_account_cascades_to_private_journal_data(
    journal_api, daily_questions, session: AsyncSession
) -> None:
    client, owner, other, _ = journal_api
    for headers in (owner, other):
        entry = await client.post(
            "/entries",
            headers={**headers, "Idempotency-Key": "same-key"},
            json={"text": "Private note"},
        )
        assert entry.status_code == 201
        assert (
            await client.post("/mood", headers=headers, json={"score": 4})
        ).status_code == 201
    assert (
        await client.request(
            "DELETE", "/users/me", headers=owner, json={"password": TEST_PASSWORD}
        )
    ).status_code == 204
    for model in (EntryModel, EntryRequestModel, MoodLogModel):
        assert await session.scalar(select(func.count()).select_from(model)) == 1


@pytest.mark.integration
async def test_deleted_entry_is_not_resurrected_by_idempotent_retry(
    journal_api, daily_questions, session: AsyncSession
) -> None:
    client, owner, _, _ = journal_api
    headers = {**owner, "Idempotency-Key": "deleted-reflection"}
    body = {"text": "A reflection to delete"}
    saved = await client.post("/entries", headers=headers, json=body)
    assert saved.status_code == 201
    assert (
        await client.delete(f"/entries/{saved.json()['id']}", headers=owner)
    ).status_code == 204

    replay = await client.post("/entries", headers=headers, json=body)
    assert replay.status_code == 404
    record = await session.scalar(select(EntryRequestModel))
    assert record is not None and record.entry_id is None
    assert await session.scalar(select(func.count()).select_from(EntryModel)) == 0


@pytest.mark.integration
async def test_progress_aggregates_dates_without_reading_another_users_journal(
    journal_api, daily_questions
) -> None:
    client, owner, other, set_time = journal_api
    first_question, second_question = daily_questions
    first = await client.post(
        "/entries", headers=owner, json={"text": "Before midnight"}
    )
    assert first.status_code == 201
    set_time(datetime(2030, 7, 15, 15, tzinfo=UTC))
    second = await client.post(
        "/entries", headers=owner, json={"text": "After midnight"}
    )
    assert second.status_code == 201
    assert (
        await client.post("/entries", headers=other, json={"text": "Separate journal"})
    ).status_code == 201
    for score in (2, 4):
        assert (
            await client.post("/mood", headers=owner, json={"score": score})
        ).status_code == 201
    assert (
        await client.post("/mood", headers=other, json={"score": 5})
    ).status_code == 201

    period = {"start_date": FIRST_DAY.isoformat(), "end_date": SECOND_DAY.isoformat()}
    calendar = await client.get("/entries/calendar", headers=owner, params=period)
    assert calendar.json() == {FIRST_DAY.isoformat(): 1, SECOND_DAY.isoformat(): 1}
    assert calendar.headers["cache-control"] == "no-store"
    filtered = await client.get(
        "/entries",
        headers=owner,
        params={
            **period,
            "end_date": FIRST_DAY.isoformat(),
            "question_id": first_question.id,
        },
    )
    assert [entry["id"] for entry in filtered.json()["items"]] == [first.json()["id"]]
    mismatch = await client.get(
        "/entries",
        headers=owner,
        params={
            **period,
            "end_date": FIRST_DAY.isoformat(),
            "question_id": second_question.id,
        },
    )
    assert mismatch.json()["items"] == []
    timeline = await client.get("/mood/timeline", headers=owner, params=period)
    assert timeline.json() == {SECOND_DAY.isoformat(): {"sum": 6, "count": 2}}
    assert timeline.headers["cache-control"] == "no-store"
    assert (
        await client.get(
            "/entries/calendar",
            headers=owner,
            params={**period, "end_date": "2032-01-01"},
        )
    ).status_code == 422


@pytest.mark.integration
async def test_create_checks_the_expected_prompt_and_updates_reject_stale_versions(
    journal_api, daily_questions
) -> None:
    client, owner, _, set_time = journal_api
    first, second = daily_questions
    headers = {**owner, "Idempotency-Key": "prompt-version"}
    old_body = {"text": "Original", "expected_question_id": first.id}
    set_time(datetime(2030, 7, 15, 15, tzinfo=UTC))
    changed = await client.post("/entries", headers=headers, json=old_body)
    assert changed.status_code == 409
    body = {**old_body, "expected_question_id": second.id}
    created = await client.post("/entries", headers=headers, json=body)
    assert created.status_code == 201
    assert (
        await client.post("/entries", headers=headers, json=old_body)
    ).status_code == 422
    saved = created.json()
    path = f"/entries/{saved['id']}"
    version = {"expected_updated_at": saved["updated_at"]}
    first_edit = await client.patch(
        path, headers=owner, json={**version, "text": "Mine"}
    )
    assert first_edit.status_code == 200
    stale_edit = await client.patch(
        path, headers=owner, json={**version, "text": "Stale"}
    )
    assert stale_edit.status_code == 409
    assert (await client.get(path, headers=owner)).json()["text"] == "Mine"
