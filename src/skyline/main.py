"""FastAPI application and conversation endpoints."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

from fastapi import FastAPI, HTTPException, Request

from skyline.agent import Advisor, Message, Reply, ToolRequest
from skyline.core.config import get_settings
from skyline.core.logging import configure_logging
from skyline.domain import CallRecord, Criteria, Evidence, Lead, Listing, SearchResult, Viewing
from skyline.services import Services, create_services, ensure_data
from skyline.voice import router as voice_router


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")


async def migrate_when_ready() -> None:
    """Wait while PostgreSQL is still starting, then migrate."""
    for attempt in range(30):
        try:
            await asyncio.to_thread(migrate)
            return
        except OSError as exc:
            if attempt == 29:
                raise SystemExit(
                    "PostgreSQL refused the connection on localhost:5432. "
                    "Start Docker Desktop, then run: docker compose up -d postgres redis qdrant"
                ) from exc
            await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.storage_mode == "postgres":
        await migrate_when_ready()
    services = await create_services(settings, initialize=False)
    await ensure_data(settings, services)
    app.state.services = services
    app.state.advisor = Advisor(services, settings)
    yield


app = FastAPI(title="Skyline Properties Dubai Voice Agent", lifespan=lifespan)
app.include_router(voice_router)


def services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


def advisor(request: Request) -> Advisor:
    return cast(Advisor, request.app.state.advisor)


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "service": "Skyline Properties Dubai Voice Agent",
        "status": "ok",
        "dashboard": "http://127.0.0.1:8501",
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/status")
async def status(request: Request) -> dict[str, str]:
    settings = get_settings()
    phone_ready = bool(settings.twilio_phone_number)
    return {
        "providers": settings.provider_mode,
        "storage": settings.storage_mode,
        "search": settings.search_mode,
        "embeddings": services(request).embedding,
        "knowledge": str(Path(settings.data_dir).name),
        "sms": "ready" if phone_ready else "missing_number",
        "phone": (
            "ready"
            if phone_ready and "localhost" not in settings.public_host
            else "missing_number"
        ),
    }


@app.post("/api/listings/search")
async def search_listings(criteria: Criteria, request: Request) -> SearchResult:
    return await services(request).listings.search(criteria, criteria.preferences)


@app.get("/api/listings/{identifier}")
async def listing_detail(identifier: str, request: Request) -> Listing:
    item = await services(request).store.listing(identifier)
    if item is None:
        raise HTTPException(404, "Listing not found")
    return item


@app.get("/api/knowledge")
async def knowledge(query: str, request: Request, topic: str | None = None) -> list[Evidence]:
    return await services(request).knowledge.search(query, topic)


@app.post("/api/advisor", response_model=Reply)
async def chat(message: Message, request: Request) -> Reply:
    return await advisor(request).respond(message)


@app.post("/api/advisor/{session_id}/end")
async def end_session(session_id: str, request: Request) -> dict[str, bool]:
    return {"ended": await advisor(request).end(session_id)}


@app.post("/api/tools")
async def execute_tool(tool: ToolRequest, request: Request) -> object:
    return await advisor(request).tools.execute(tool)


@app.get("/api/calls")
async def calls(request: Request) -> list[CallRecord]:
    return sorted(await services(request).store.calls(), key=lambda c: c.started_at, reverse=True)


@app.get("/api/leads")
async def leads(request: Request) -> list[Lead]:
    return await services(request).store.leads()


@app.get("/api/viewings")
async def viewings(request: Request) -> list[Viewing]:
    return await services(request).store.viewings()
