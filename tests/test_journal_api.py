from asyncio import gather, timeout
from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from auth.infrastructure.jwt_service import JwtTokenService
from core.database import get_session
from core.dates import utc_now
from core.settings import get_settings
from entries.infrastructure.models import EntryModel, EntryRequestModel
from main import create_app
from mood.infrastructure.models import MoodLogModel
from questions.infrastructure.models import QuestionModel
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
    owner = UsersModel(email="owner@example.com", role="user", timezone="Asia/Tokyo")
    other = UsersModel(email="other@example.com", role="user", timezone="UTC")
    session.add_all([owner, other])
    await session.commit()

    settings = get_settings()
    app = create_app(settings)
    token_service = JwtTokenService(settings)
    sessions = async_sessionmaker(session.bind, expire_on_commit=False)
    now = START

    def set_time(value: datetime) -> None:
        nonlocal now
        now = value

    async def request_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as scoped_session:
            yield scoped_session

    def auth(user: UsersModel) -> dict[str, str]:
        return {"Authorization": f"Bearer {token_service.issue_access(user.id)}"}

    app.dependency_overrides[get_session] = request_session
    app.dependency_overrides[utc_now] = lambda: now
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, auth(owner), auth(other), set_time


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
async def test_entry_search_is_literal_case_insensitive_and_owner_scoped(
    journal_api, daily_questions
) -> None:
    client, owner, other, _ = journal_api
    for headers, text in (
        (owner, "We are 100%_Done/path."),
        (owner, "We are 100XYDone/path."),
        (other, "Private 100%_Done/path."),
    ):
        response = await client.post("/entries", headers=headers, json={"text": text})
        assert response.status_code == 201
    response = await client.get("/entries", headers=owner, params={"q": "%_dONE/path"})
    assert response.status_code == 200
    assert [item["text"] for item in response.json()["items"]] == [
        "We are 100%_Done/path."
    ]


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
    assert (await client.delete("/users/me", headers=owner)).status_code == 204
    for model in (EntryModel, EntryRequestModel, MoodLogModel):
        assert await session.scalar(select(func.count()).select_from(model)) == 1
