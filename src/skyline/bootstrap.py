"""Initialize the Compose services and start the API."""

import asyncio

import uvicorn
from alembic import command
from alembic.config import Config

from skyline.core.config import get_settings
from skyline.services import create_services, ensure_data


async def initialize() -> None:
    settings = get_settings()
    services = await create_services(settings, initialize=False)
    for attempt in range(20):
        try:
            await ensure_data(settings, services)
            return
        except Exception:
            if attempt == 19:
                raise
            await asyncio.sleep(2)


def main() -> None:
    command.upgrade(Config("alembic.ini"), "head")
    asyncio.run(initialize())
    uvicorn.run("skyline.main:app", host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()
