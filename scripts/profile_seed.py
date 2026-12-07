"""Prepare the empty olea_perf database used by the HTTP profiling workload."""

import asyncio

import asyncpg  # type: ignore[import-untyped]
from argon2 import PasswordHasher

from scripts.seed_perf import perf_dsn, require_perf_database, seed


async def prepare() -> None:
    await seed()
    connection = await asyncpg.connect(perf_dsn())
    try:
        await require_perf_database(connection)
        password_hash = PasswordHasher(
            time_cost=2, memory_cost=65536, parallelism=1
        ).hash("OleaSyntheticBenchmark-123")
        await connection.execute("UPDATE users SET hashed_password=$1", password_hash)
        await connection.execute(
            "INSERT INTO questions(question, for_day) "
            "VALUES ('What went well today?', CURRENT_DATE)"
        )
        await connection.execute("VACUUM ANALYZE users, questions")
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(prepare())
