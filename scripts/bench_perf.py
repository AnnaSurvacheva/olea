"""Capture warm PostgreSQL statistics, JSON plans, and HTTP read smoke evidence."""

import argparse
import asyncio
import json
import os
from datetime import UTC, date, datetime, timedelta
from hashlib import md5
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

import asyncpg  # type: ignore[import-untyped]

from auth.infrastructure.jwt_service import JwtTokenService
from auth.infrastructure.refresh_token_service import OpaqueRefreshTokenService
from core.settings import get_settings
from scripts.seed_perf import perf_dsn, require_perf_database

USER = "perf-user-1@example.com"
START = date(2040, 1, 10)
END = date(2040, 3, 9)
TERM = "auroraseed"
ENTRIES = "id, question_id, text, created_at, updated_at"
MOODS = "id, score, day, created_at"
PAGE = "ORDER BY created_at DESC, id DESC LIMIT 21"


async def queries(connection: asyncpg.Connection, owner: int, phase: str):
    entry_cursor = await connection.fetchrow(
        """
        SELECT created_at, id FROM entries WHERE user_id = $1
        ORDER BY created_at DESC, id DESC OFFSET 90 LIMIT 1
        """,
        owner,
    )
    entry_columns = f"{ENTRIES}, user_id" if phase == "before" else ENTRIES
    mood_columns = f"{MOODS}, user_id" if phase == "before" else MOODS
    credentials = ",hashed_password,apple_sub" if phase == "before" else ""
    search = (
        "lower(text) LIKE ('%' || lower($2) || '%') ESCAPE '/'"
        if phase == "before"
        else "search_vector @@ websearch_to_tsquery('pg_catalog.simple', $2)"
    )
    return {
        "profile_version": (
            "SELECT profile_cache_version FROM users WHERE id = $1",
            (owner,),
        ),
        "profile_row": (
            f"SELECT id,email,display_name,timezone,created_at,role{credentials},"
            "profile_cache_version,mood_cache_version "
            "FROM users WHERE id = $1",
            (owner,),
        ),
        "entries_first": (
            f"SELECT {entry_columns} FROM entries WHERE user_id = $1 {PAGE}",
            (owner,),
        ),
        "entries_cursor": (
            f"SELECT {entry_columns} FROM entries WHERE user_id = $1 "
            f"AND (created_at, id) < ($2, $3) {PAGE}",
            (owner, entry_cursor["created_at"], entry_cursor["id"]),
        ),
        "entries_search": (
            f"SELECT {entry_columns} FROM entries WHERE user_id = $1 "
            f"AND {search} {PAGE}",
            (owner, TERM),
        ),
        "mood_recent": (
            f"SELECT {mood_columns} FROM mood_logs WHERE user_id = $1 {PAGE}",
            (owner,),
        ),
        "mood_period": (
            f"SELECT {mood_columns} FROM mood_logs WHERE user_id = $1 "
            f"AND day BETWEEN $2 AND $3 {PAGE}",
            (owner, START, START),
        ),
        "mood_aggregate": (
            "SELECT score, count(*) FROM mood_logs WHERE user_id = $1 "
            "AND day BETWEEN $2 AND $3 GROUP BY score",
            (owner, START, END),
        ),
        "refresh_hash": (
            "SELECT * FROM refresh_tokens WHERE token_hash = $1 FOR UPDATE",
            (
                md5(b"perf-token-60", usedforsecurity=False).hexdigest()
                + md5(b"perf-token-b-60", usedforsecurity=False).hexdigest(),
            ),
        ),
        "refresh_active_family": (
            "SELECT id FROM refresh_tokens WHERE family_id = $1 "
            "AND revoked_at IS NULL FOR UPDATE",
            (md5(b"perf-family-0", usedforsecurity=False).hexdigest(),),
        ),
        "refresh_cleanup_candidates": (
            "SELECT id FROM refresh_tokens WHERE expires_at <= $1 OR revoked_at <= $2",
            (datetime(2040, 1, 15, tzinfo=UTC), datetime(2039, 12, 17, tzinfo=UTC)),
        ),
    }


def smoke_http(base: str, token: str, rounds: int) -> dict[str, int]:
    date_query = urlencode({"start_date": START, "end_date": END})
    paths = (
        "/users/me",
        "/entries",
        f"/entries?q={TERM}",
        f"/mood/aggregate?{date_query}",
    )
    responses = dict.fromkeys(paths, 0)
    for _ in range(rounds):
        for path in paths:
            request = Request(
                base.rstrip("/") + path, headers={"Authorization": f"Bearer {token}"}
            )
            with urlopen(request, timeout=10) as response:
                if response.status != 200:
                    raise RuntimeError(
                        f"HTTP benchmark failed: {path} {response.status}"
                    )
                response.read()
                responses[path] += 1
    return responses


async def measure(phase: str, rounds: int, http: str | None) -> dict:
    connection = await asyncpg.connect(perf_dsn())
    try:
        await require_perf_database(connection)
        owner = await connection.fetchval("SELECT id FROM users WHERE email = $1", USER)
        workload = await queries(connection, owner, phase)
        responses = {}
        http_stats = []
        if http is not None:
            family_id = str(uuid4())
            await connection.execute(
                """INSERT INTO refresh_tokens
                   (user_id, token_hash, family_id, jti, expires_at)
                   VALUES ($1, $2, $3, $4, $5)""",
                owner,
                OpaqueRefreshTokenService().generate().token_hash,
                family_id,
                str(uuid4()),
                datetime.now(UTC) + timedelta(minutes=10),
            )
            token = JwtTokenService(get_settings()).issue_access(owner, family_id)
            await reset_stats(connection)
            try:
                responses = await asyncio.to_thread(smoke_http, http, token, 20)
            finally:
                await connection.execute(
                    "DELETE FROM refresh_tokens WHERE family_id = $1", family_id
                )
            http_stats = [
                dict(row)
                for row in await connection.fetch("""
                    SELECT query, calls, total_exec_time, mean_exec_time
                    FROM pg_stat_statements
                    WHERE dbid = (SELECT oid FROM pg_database
                                  WHERE datname = current_database())
                      AND query ~* '^SELECT '
                      AND query ~*
                          '[[:space:]]FROM[[:space:]]+(users|entries|mood_logs)([[:space:]]|$)'
                    ORDER BY total_exec_time DESC
                """)
            ]
        for _ in range(5):
            for name, (query, args) in workload.items():
                await connection.fetch(f"/* perf:{name} */ {query}", *args)

        await reset_stats(connection)
        for _ in range(rounds):
            for name, (query, args) in workload.items():
                await connection.fetch(f"/* perf:{name} */ {query}", *args)

        stats = await connection.fetch("""
            SELECT query, calls, total_exec_time, mean_exec_time, rows,
                   shared_blks_hit, shared_blks_read
            FROM pg_stat_statements
            WHERE dbid = (
                SELECT oid FROM pg_database WHERE datname = current_database()
            )
                AND left(query, 8) = '/* perf:'
            ORDER BY total_exec_time DESC
        """)
        if len(stats) != len(workload) or any(row["calls"] != rounds for row in stats):
            raise RuntimeError("Incomplete pg_stat_statements sample")

        plans = {}
        for name, (query, args) in workload.items():
            raw = await connection.fetchval(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, *args
            )
            plans[name] = json.loads(raw)[0]
        return {
            "phase": phase,
            "postgres": await connection.fetchval("SHOW server_version"),
            "slow_query_threshold": await connection.fetchval(
                "SHOW log_min_duration_statement"
            ),
            "rounds": rounds,
            "http_reads": responses,
            "http_stats": http_stats,
            "stats": [dict(row) for row in stats],
            "plans": plans,
        }
    finally:
        await connection.close()


async def reset_stats(connection: asyncpg.Connection) -> None:
    await connection.execute("""
        SELECT pg_stat_statements_reset(0, (
            SELECT oid FROM pg_database WHERE datname = current_database()
        ))
    """)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["before", "after"])
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--http", default=os.getenv("PERF_HTTP_URL"))
    arguments = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(measure(arguments.phase, arguments.rounds, arguments.http)),
            indent=2,
        )
    )
