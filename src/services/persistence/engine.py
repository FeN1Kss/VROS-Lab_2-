from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from src.configs.settings import Settings


async def init_engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=0,
        isolation_level="AUTOCOMMIT",
        connect_args={"options": "-c timezone=UTC"},
    )
    try:
        yield engine
    finally:
        await engine.dispose()
