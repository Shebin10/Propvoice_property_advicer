"""FastAPI application entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from skyline.core.config import get_settings
from skyline.core.logging import configure_logging


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    yield


app = FastAPI(title="Skyline Properties Dubai Voice Agent", lifespan=lifespan)


@app.get("/", tags=["health"])
async def root() -> dict[str, str]:
    return {"service": "Skyline Properties Dubai Voice Agent", "status": "ok"}


@app.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "ok"}
