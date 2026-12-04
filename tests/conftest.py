"""Shared fixtures for tests that need a real database."""

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from answers.infrastructure.model import AnswerModel  # noqa: F401
from auth.infrastructure.models import RefreshTokenModel  # noqa: F401
from core.database import Base
from core.settings import DatabaseSettings
from entries.infrastructure.models import EntryModel  # noqa: F401
from mood.infrastructure.models import MoodLogModel  # noqa: F401
from questions.infrastructure.models import QuestionModel  # noqa: F401
from users.infrastructure.models import UsersModel  # noqa: F401

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://localhost:5432/reflection_db_test",
)
PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def migrated_test_database() -> None:
    """Apply the project migrations to the isolated integration-test database."""
    if DatabaseSettings().database_url.get_secret_value() == TEST_DATABASE_URL:
        raise RuntimeError("TEST_DATABASE_URL must not point at DATABASE_URL")

    environment = os.environ.copy()
    environment["DATABASE_URL"] = TEST_DATABASE_URL
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        env=environment,
        check=True,
    )


@pytest.fixture
async def session(migrated_test_database: None) -> AsyncIterator[AsyncSession]:
    """Give each test clean tables in the migration-managed test database."""
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            for table in reversed(Base.metadata.sorted_tables):
                await connection.execute(delete(table))

        async with AsyncSession(engine, expire_on_commit=False) as test_session:
            yield test_session

        async with engine.begin() as connection:
            for table in reversed(Base.metadata.sorted_tables):
                await connection.execute(delete(table))
    finally:
        await engine.dispose()
