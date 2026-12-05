from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core.settings import DatabaseSettings


@asynccontextmanager
async def task_sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Create and dispose connections within the worker child and its event loop."""
    engine = create_async_engine(
        DatabaseSettings().database_url.get_secret_value(),
        hide_parameters=True,
        poolclass=NullPool,
    )
    try:
        yield async_sessionmaker(engine)
    finally:
        await engine.dispose()
