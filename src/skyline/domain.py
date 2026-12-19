"""Data shared by the API, advisor, and storage layers."""

from datetime import UTC, date, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

Transaction = Literal["rent", "buy"]
PropertyType = Literal["apartment", "villa", "townhouse", "studio"]


class Listing(BaseModel):
    id: str
    title: str
    area: str
    type: PropertyType
    bedrooms: int = Field(ge=0, le=20)
    bathrooms: int = Field(ge=1)
    size_sqft: int = Field(gt=0)
    price_aed: int = Field(gt=0)
    transaction: Transaction
    furnished: bool
    view: str
    floor: int
    amenities: list[str]
    parking: int
    pets_allowed: bool
    available_from: date
    description: str


class Criteria(BaseModel):
    area: str | None = None
    type: PropertyType | None = None
    bedrooms: int | None = Field(default=None, ge=0, le=20)
    min_budget: int | None = Field(default=None, ge=0)
    max_budget: int | None = Field(default=None, ge=0)
    transaction: Transaction | None = None
    furnished: bool | None = None
    amenities: list[str] = Field(default_factory=list)
    move_in: date | None = None
    preferences: str = ""


class SearchResult(BaseModel):
    listings: list[Listing]
    relaxed: str | None = None


class Section(BaseModel):
    id: str
    source: str
    topic: str
    title: str
    text: str


class Evidence(BaseModel):
    section: Section
    score: float


class TranscriptLine(BaseModel):
    role: Literal["caller", "advisor"]
    text: str
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TurnMetrics(BaseModel):
    stt_ms: float = 0
    retrieval_ms: float = 0
    llm_first_ms: float = 0
    tts_first_ms: float = 0
    total_ms: float = 0


class CallRecord(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ended_at: datetime | None = None
    transcript: list[TranscriptLine] = Field(default_factory=list)
    metrics: list[TurnMetrics] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    summary: str = ""
    criteria: Criteria = Field(default_factory=Criteria)
    intent: str = "unknown"
    sentiment: str = "neutral"
    lead_score: str = "cold"
    lead_score_reason: str = "No property requirements recorded"
    viewings_booked: int = 0
    handoff: bool = False
    handoff_reason: str = ""


class Viewing(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    listing_id: str
    at: datetime
    name: str
    phone: str
    status: Literal["booked", "cancelled"] = "booked"


class Lead(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str = ""
    phone: str = ""
    criteria: Criteria
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
