"""Run migrations against the configured async PostgreSQL database."""

import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from skyline.core.config import get_settings
from skyline.storage import Base


async def migrate() -> None:
    engine = create_async_engine(get_settings().database_url)
    async with engine.connect() as connection:

        def run(sync_connection: object) -> None:
            context.configure(connection=sync_connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()

        await connection.run_sync(run)
    await engine.dispose()


asyncio.run(migrate())
