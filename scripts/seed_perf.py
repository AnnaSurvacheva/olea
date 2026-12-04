"""Seed an empty disposable olea_perf database using deterministic PostgreSQL SQL."""

import asyncio
import os

import asyncpg  # type: ignore[import-untyped]


def perf_dsn() -> str:
    return os.environ["PERF_DATABASE_URL"].replace(
        "postgresql+asyncpg://", "postgresql://", 1
    )


async def require_perf_database(connection: asyncpg.Connection) -> None:
    name = await connection.fetchval("SELECT current_database()")
    if name != "olea_perf":
        raise SystemExit("This script requires a disposable database named olea_perf")


async def seed() -> None:
    connection = await asyncpg.connect(perf_dsn())
    try:
        await require_perf_database(connection)
        async with connection.transaction():
            await connection.execute(
                "LOCK TABLE users, questions IN ACCESS EXCLUSIVE MODE"
            )
            if await connection.fetchval("""
                SELECT EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM questions)
            """):
                raise SystemExit("olea_perf must be empty before seeding")
            await connection.execute("""
                INSERT INTO users(email, role, timezone, display_name)
                SELECT 'perf-user-' || n || '@example.com', 'user', 'UTC',
                       'Synthetic ' || n
                FROM generate_series(1, 2500) AS n ORDER BY n
            """)
            await connection.execute("""
                INSERT INTO questions(question, for_day)
                VALUES ('Synthetic performance benchmark question', DATE '2040-01-01')
            """)
            await connection.execute("""
                WITH owners AS (
                    SELECT id, row_number() OVER (ORDER BY id) AS slot FROM users
                ), rows AS (
                    SELECT n, CASE WHEN n <= 40000 THEN 1 ELSE 2 + n % 2499 END AS slot,
                           TIMESTAMPTZ '2040-01-01 00:00:00+00'
                               + n * INTERVAL '1 minute' AS stamp
                    FROM generate_series(1, 120000) AS n
                )
                INSERT INTO entries(user_id, question_id, text, created_at, updated_at)
                SELECT owners.id, (SELECT min(id) FROM questions),
                       repeat('ordinary journal reflection work personal update ', 4)
                           || CASE WHEN n % 997 = 0 THEN 'auroraseed'
                                   ELSE 'routine' END,
                       stamp, stamp
                FROM rows JOIN owners USING (slot) ORDER BY n
            """)
            await connection.execute("""
                WITH owners AS (
                    SELECT id, row_number() OVER (ORDER BY id) AS slot FROM users
                ), rows AS (
                    SELECT n, CASE WHEN n <= 60000 THEN 1 ELSE 2 + n % 2499 END AS slot,
                           DATE '2040-01-01' + (n % 730) AS day
                    FROM generate_series(1, 350000) AS n
                )
                INSERT INTO mood_logs(user_id, score, day, created_at)
                SELECT owners.id, 1 + (n / 61) % 5, day,
                       day::timestamp AT TIME ZONE 'UTC'
                           + (n % 86400) * INTERVAL '1 second'
                FROM rows JOIN owners USING (slot) ORDER BY n
            """)
            await connection.execute("""
                WITH owners AS (
                    SELECT id, row_number() OVER (ORDER BY id) AS slot FROM users
                )
                INSERT INTO refresh_tokens
                    (user_id, token_hash, family_id, jti, expires_at, revoked_at)
                SELECT owners.id, md5('perf-token-' || n) || md5('perf-token-b-' || n),
                       md5('perf-family-' || ((n - 1) / 60)), md5('perf-jti-' || n),
                       CASE WHEN n % 20000 = 0 THEN TIMESTAMPTZ '2039-03-01 00:00:00+00'
                            ELSE TIMESTAMPTZ '2040-03-01 00:00:00+00' END,
                       CASE WHEN n % 60 = 0 THEN NULL
                            WHEN n % 35000 = 0 THEN TIMESTAMPTZ '2039-06-01 00:00:00+00'
                            ELSE TIMESTAMPTZ '2040-01-01 00:00:00+00' END
                FROM generate_series(1, 150000) AS n
                JOIN owners ON owners.slot = 1 + (n - 1) / 60
                ORDER BY n
            """)
        await connection.execute(
            "VACUUM ANALYZE users, entries, mood_logs, refresh_tokens"
        )
        print(
            "Seeded olea_perf: 2500 users, 120000 entries, 350000 moods, 150000 tokens"
        )
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(seed())
