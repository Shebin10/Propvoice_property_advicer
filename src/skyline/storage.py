"""Async persistence for listings, viewings, leads, and calls."""

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import Boolean, Integer, String, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import JSON

from skyline.catalog import matches, synthetic_listings
from skyline.domain import CallRecord, Criteria, Lead, Listing, Viewing


class Base(DeclarativeBase):
    pass


JsonType = JSON().with_variant(JSONB, "postgresql")


class ListingRow(Base):
    __tablename__ = "listings"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    area: Mapped[str] = mapped_column(String(100), index=True)
    type: Mapped[str] = mapped_column(String(30), index=True)
    bedrooms: Mapped[int] = mapped_column(Integer, index=True)
    price_aed: Mapped[int] = mapped_column(Integer, index=True)
    transaction: Mapped[str] = mapped_column(String(10), index=True)
    furnished: Mapped[bool] = mapped_column(Boolean)
    payload: Mapped[dict[str, object]] = mapped_column(JsonType)


class CallRow(Base):
    __tablename__ = "calls"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    payload: Mapped[dict[str, object]] = mapped_column(JsonType)


class LeadRow(Base):
    __tablename__ = "leads"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    payload: Mapped[dict[str, object]] = mapped_column(JsonType)


class ViewingRow(Base):
    __tablename__ = "viewings"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    payload: Mapped[dict[str, object]] = mapped_column(JsonType)


class AgentRow(Base):
    __tablename__ = "agents"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    payload: Mapped[dict[str, object]] = mapped_column(JsonType)


class Store(Protocol):
    async def seed(self, listings: Sequence[Listing]) -> None: ...
    async def listings(self, criteria: Criteria) -> list[Listing]: ...
    async def listing(self, identifier: str) -> Listing | None: ...
    async def save_call(self, call: CallRecord) -> None: ...
    async def calls(self) -> list[CallRecord]: ...
    async def save_lead(self, lead: Lead) -> None: ...
    async def leads(self) -> list[Lead]: ...
    async def save_viewing(self, viewing: Viewing) -> None: ...
    async def viewings(self) -> list[Viewing]: ...


class MemoryStore:
    def __init__(self) -> None:
        self._listings = {item.id: item for item in synthetic_listings()}
        self._calls: dict[str, CallRecord] = {}
        self._leads: dict[str, Lead] = {}
        self._viewings: dict[str, Viewing] = {}

    async def seed(self, listings: Sequence[Listing]) -> None:
        self._listings.update({item.id: item for item in listings})

    async def listings(self, criteria: Criteria) -> list[Listing]:
        return [item for item in self._listings.values() if matches(item, criteria)]

    async def listing(self, identifier: str) -> Listing | None:
        return self._listings.get(identifier)

    async def save_call(self, call: CallRecord) -> None:
        self._calls[call.id] = call.model_copy(deep=True)

    async def calls(self) -> list[CallRecord]:
        return list(self._calls.values())

    async def save_lead(self, lead: Lead) -> None:
        self._leads[lead.id] = lead

    async def leads(self) -> list[Lead]:
        return list(self._leads.values())

    async def save_viewing(self, viewing: Viewing) -> None:
        self._viewings[viewing.id] = viewing

    async def viewings(self) -> list[Viewing]:
        return list(self._viewings.values())


class PostgresStore:
    def __init__(self, url: str) -> None:
        self.engine = create_async_engine(url, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def seed(self, listings: Sequence[Listing]) -> None:
        async with self.sessions.begin() as session:
            for item in listings:
                await session.merge(
                    ListingRow(
                        id=item.id,
                        area=item.area,
                        type=item.type,
                        bedrooms=item.bedrooms,
                        price_aed=item.price_aed,
                        transaction=item.transaction,
                        furnished=item.furnished,
                        payload=item.model_dump(mode="json"),
                    )
                )

    async def listings(self, criteria: Criteria) -> list[Listing]:
        query = select(ListingRow)
        for column, value in (
            (ListingRow.area, criteria.area),
            (ListingRow.type, criteria.type),
            (ListingRow.bedrooms, criteria.bedrooms),
            (ListingRow.transaction, criteria.transaction),
            (ListingRow.furnished, criteria.furnished),
        ):
            if value is not None:
                query = query.where(column == value)
        if criteria.min_budget is not None:
            query = query.where(ListingRow.price_aed >= criteria.min_budget)
        if criteria.max_budget is not None:
            query = query.where(ListingRow.price_aed <= criteria.max_budget)
        async with self.sessions() as session:
            rows = (await session.scalars(query)).all()
            return [
                item
                for row in rows
                if matches(item := Listing.model_validate(row.payload), criteria)
            ]

    async def listing(self, identifier: str) -> Listing | None:
        async with self.sessions() as session:
            row = await session.get(ListingRow, identifier)
            return Listing.model_validate(row.payload) if row else None

    async def save_call(self, call: CallRecord) -> None:
        async with self.sessions.begin() as session:
            await session.merge(CallRow(id=call.id, payload=call.model_dump(mode="json")))

    async def calls(self) -> list[CallRecord]:
        async with self.sessions() as session:
            return [
                CallRecord.model_validate(row.payload)
                for row in (await session.scalars(select(CallRow))).all()
            ]

    async def save_lead(self, lead: Lead) -> None:
        async with self.sessions.begin() as session:
            await session.merge(LeadRow(id=lead.id, payload=lead.model_dump(mode="json")))

    async def leads(self) -> list[Lead]:
        async with self.sessions() as session:
            return [
                Lead.model_validate(row.payload)
                for row in (await session.scalars(select(LeadRow))).all()
            ]

    async def save_viewing(self, viewing: Viewing) -> None:
        async with self.sessions.begin() as session:
            await session.merge(ViewingRow(id=viewing.id, payload=viewing.model_dump(mode="json")))

    async def viewings(self) -> list[Viewing]:
        async with self.sessions() as session:
            return [
                Viewing.model_validate(row.payload)
                for row in (await session.scalars(select(ViewingRow))).all()
            ]
