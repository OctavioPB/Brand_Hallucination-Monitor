"""Async SQLAlchemy engine and session factory."""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from apps.api.config import get_settings

settings = get_settings()

# asyncpg connect args: when running behind PgBouncer in transaction pool mode,
# prepared statements must be disabled (statement_cache_size=0).
# This is a no-op when connecting directly to PostgreSQL.
_CONNECT_ARGS: dict[str, object] = {"statement_cache_size": 0}

engine = create_async_engine(
    settings.database_url,
    echo=not settings.is_production,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    connect_args=_CONNECT_ARGS,
)

AsyncSessionFactory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency — yields an async DB session per request."""
    async with AsyncSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
