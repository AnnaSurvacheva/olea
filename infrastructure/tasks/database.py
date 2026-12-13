from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.database import create_database_engine
from core.settings import DatabaseSettings


@asynccontextmanager
async def task_sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Create and dispose connections within the worker child and its event loop."""
    engine = create_database_engine(DatabaseSettings(), use_null_pool=True)
    try:
        yield async_sessionmaker(engine)
    finally:
        await engine.dispose()
