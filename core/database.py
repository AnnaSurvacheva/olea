from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool

from core.settings import DatabaseSettings


def create_database_engine(
    settings: DatabaseSettings, *, use_null_pool: bool = False
) -> AsyncEngine:
    connect_args = {}
    if settings.database_transaction_pooler:
        # PgBouncer tracks the protocol-level prepares that SQLAlchemy still sends.
        connect_args = {
            "prepared_statement_cache_size": 0,
            "statement_cache_size": 0,
            "timeout": 4,
        }
        if not use_null_pool:
            return create_async_engine(
                settings.database_url.get_secret_value(),
                hide_parameters=True,
                connect_args=connect_args,
                poolclass=AsyncAdaptedQueuePool,
                pool_size=settings.database_pool_size,
                max_overflow=settings.database_max_overflow,
                pool_timeout=settings.database_pool_timeout,
                pool_pre_ping=True,
            )
    return create_async_engine(
        settings.database_url.get_secret_value(),
        hide_parameters=True,
        connect_args=connect_args,
        poolclass=NullPool if use_null_pool else None,
    )


engine = create_database_engine(DatabaseSettings())


AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models in the project."""


async def get_session() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session
