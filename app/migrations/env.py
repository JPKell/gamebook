"""Alembic runs as the app's migrate role (DATABASE_URL_FILE for the one-shot `migrate` service)."""

import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import AsyncEngine
from suite_common.db import Base, create_engine

from app import models  # noqa: F401  (registers tables)
from app.settings import Settings


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    engine: AsyncEngine = create_engine(Settings())  # type: ignore[call-arg]
    async with engine.connect() as conn:
        await conn.run_sync(run)
        await conn.commit()
    await engine.dispose()


asyncio.run(main())
