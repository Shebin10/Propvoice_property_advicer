"""Conversation state, tool execution, and deterministic offline advisor."""

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from time import perf_counter
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field

from skyline.analytics import finalize
from skyline.catalog import extract_criteria
from skyline.core.config import Settings
from skyline.domain import (
    CallRecord,
    Criteria,
    Evidence,
    Lead,
    SearchResult,
    TranscriptLine,
    TurnMetrics,
    Viewing,
)
from skyline.providers.live import OpenAIChat
from skyline.services import Services, elapsed_ms
from skyline.sessions import SessionStore

DUBAI_TIME = timezone(timedelta(hours=4))


class Conversation(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    criteria: Criteria = Field(default_factory=Criteria)
    shortlist: list[str] = Field(default_factory=list)
    call: CallRecord = Field(default_factory=CallRecord)
    pending: dict[str, str] = Field(default_factory=dict)
    turns: int = 0


class Message(BaseModel):
    session_id: str | None = None
    text: str = Field(min_length=1, max_length=2000)


class Reply(BaseModel):
    session_id: str
    text: str
    listing_ids: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    handoff: bool = False


class ToolRequest(BaseModel):
    name: Literal[
        "search_listings",
        "get_listing_details",
        "search_knowledge_base",
        "save_lead_requirements",
        "check_viewing_slots",
        "book_viewing",
        "reschedule_viewing",
        "cancel_viewing",
        "send_sms_summary",
        "transfer_to_human",
        "end_call",
    ]
    arguments: dict[str, object] = Field(default_factory=dict)


class ToolArgs(BaseModel):
    listing_id: str = ""
    listing_ids: list[str] = Field(default_factory=list)
    query: str = ""
    topic: str | None = None
    criteria: Criteria = Field(default_factory=Criteria)
    name: str = ""
    phone: str = ""
    at: datetime | None = None
    viewing_id: str = ""
    confirmed: bool = False
    consent: bool = False
    reason: str = ""


class SmsSender:
    async def send(self, phone: str, body: str) -> str:
        raise NotImplementedError


class MockSmsSender(SmsSender):
    async def send(self, phone: str, body: str) -> str:
        return "mock-sms-" + str(uuid4())


class TwilioSmsSender(SmsSender):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def send(self, phone: str, body: str) -> str:
        if not self.settings.twilio_phone_number:
            return "SMS was not sent because TWILIO_PHONE_NUMBER is not set."
        sid = self.settings.twilio_account_sid
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(
                    f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                    auth=(sid, self.settings.twilio_auth_token.get_secret_value()),
                    data={"From": self.settings.twilio_phone_number, "To": phone, "Body": body},
                )
                response.raise_for_status()
                return str(response.json()["sid"])
        except httpx.HTTPError:
            return "SMS was not sent because Twilio rejected the request."


class ToolExecutor:
    def __init__(self, services: Services, sms: SmsSender) -> None:
        self.services = services
        self.sms = sms

    async def execute(self, request: ToolRequest) -> object:
        args = ToolArgs.model_validate(request.arguments)
        store = self.services.store
        if request.name == "search_listings":
            return await self.services.listings.search(args.criteria, args.query)
        if request.name == "get_listing_details":
            return await store.listing(args.listing_id)
        if request.name == "search_knowledge_base":
            evidence = await self.services.knowledge.search(args.query, args.topic)
            return [item for item in evidence if item.score >= 0.25]
        if request.name == "save_lead_requirements":
            if (args.name or args.phone) and not args.consent:
                return "Contact details require caller consent."
            lead = Lead(name=args.name, phone=args.phone, criteria=args.criteria)
            await store.save_lead(lead)
            return lead
        if request.name == "check_viewing_slots":
            if not await store.listing(args.listing_id):
                return []
            start = args.at or datetime.now(UTC) + timedelta(days=1)
            taken = {
                v.at
                for v in await store.viewings()
                if v.listing_id == args.listing_id and v.status == "booked"
            }
            return [
                slot
                for hour in (10, 12, 15, 17)
                if (slot := start.replace(hour=hour, minute=0, second=0, microsecond=0))
                not in taken
            ]
        if request.name in {"book_viewing", "reschedule_viewing", "cancel_viewing"}:
            if not args.confirmed:
                return "Please confirm the viewing details first."
            if request.name == "cancel_viewing":
                viewing = next((v for v in await store.viewings() if v.id == args.viewing_id), None)
                if viewing is None:
                    return "Viewing not found."
                viewing.status = "cancelled"
            elif request.name == "reschedule_viewing":
                viewing = next((v for v in await store.viewings() if v.id == args.viewing_id), None)
                if viewing is None or args.at is None:
                    return "Viewing or new time not found."
                if args.at.tzinfo is None or args.at <= datetime.now(UTC):
                    return "Please choose a future time with a time zone."
                if any(
                    v.id != viewing.id
                    and v.listing_id == viewing.listing_id
                    and v.at == args.at
                    and v.status == "booked"
                    for v in await store.viewings()
                ):
                    return "That viewing time is already booked."
                viewing.at = args.at
            else:
                if not (args.at and args.name and args.phone and args.consent):
                    return "A confirmed time, name, phone and consent are required."
                if not await store.listing(args.listing_id):
                    return "Listing not found."
                if args.at.tzinfo is None or args.at <= datetime.now(UTC):
                    return "Please choose a future time with a time zone."
                if any(
                    v.listing_id == args.listing_id and v.at == args.at and v.status == "booked"
                    for v in await store.viewings()
                ):
                    return "That viewing time is already booked."
                viewing = Viewing(
                    listing_id=args.listing_id, at=args.at, name=args.name, phone=args.phone
                )
            await store.save_viewing(viewing)
            return viewing
        if request.name == "send_sms_summary":
            if not args.consent or not args.phone:
                return "SMS consent and a destination are required."
            homes = [item for key in args.listing_ids if (item := await store.listing(key))]
            if not homes:
                return "No matching shortlist was provided."
            body = "Skyline property shortlist: " + "; ".join(
                f"{item.id} {item.title}, AED {item.price_aed:,}" for item in homes[:3]
            )
            return await self.sms.send(args.phone, body)
        if request.name == "transfer_to_human":
            return {
                "handoff": True,
                "reason": args.reason or "Caller requested a person",
                "call_placed": False,
                "detail": "Recorded only. TWILIO_PHONE_NUMBER is not set.",
            }
        return {"ended": True}


class Advisor:
    def __init__(self, services: Services, settings: Settings) -> None:
        self.services = services
        sms: SmsSender = (
            TwilioSmsSender(settings) if settings.provider_mode == "live" else MockSmsSender()
        )
        self.tools = ToolExecutor(services, sms)
        self.sessions = SessionStore(
            settings.redis_url if settings.session_mode == "redis" else None
        )
        self.settings = settings

    async def _session(self, identifier: str | None) -> Conversation:
        if identifier:
            value = await self.sessions.get(identifier)
            if value:
                return Conversation.model_validate_json(value)
        return Conversation(id=identifier or str(uuid4()))

    async def _save_session(self, state: Conversation) -> None:
        await self.sessions.put(state.id, state.model_dump_json())

    async def _action(self, state: Conversation, text: str) -> str | None:
        """Collect viewing and follow up details one question at a time."""
        lower = text.casefold().strip()
        pending = state.pending
        stage = pending.get("stage")
        if stage == "viewing_time":
            try:
                at = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
                if at.tzinfo is None:
                    at = at.replace(tzinfo=DUBAI_TIME)
            except ValueError:
                return "Please give the date and time in the form 2028-01-05 10:00."
            slots = await self.tools.execute(
                ToolRequest(
                    name="check_viewing_slots",
                    arguments={"listing_id": pending["listing_id"], "at": at.isoformat()},
                )
            )
            if not isinstance(slots, list) or at not in slots:
                return "That time is unavailable. Please choose another viewing time."
            pending["at"] = at.isoformat()
            pending["stage"] = "viewing_name"
            state.call.tools.append("check_viewing_slots")
            return "What name should I put on the viewing?"
        if stage == "viewing_name":
            pending["name"] = text.strip()
            pending["stage"] = "viewing_phone"
            return "May I save your phone number for the viewing? If yes, please give the number."
        if stage == "viewing_phone":
            if not re.fullmatch(r"\+\d{8,15}", text.strip()):
                return "Please give a phone number with its country code, starting with plus."
            pending["phone"] = text.strip()
            pending["stage"] = "viewing_confirm"
            return (
                f"Please confirm the viewing for {pending['listing_id']} at {pending['at']} "
                f"under {pending['name']}, using {pending['phone']}. Say yes to book."
            )
        if stage == "viewing_confirm":
            if lower not in {"yes", "confirm", "yes please"}:
                pending.clear()
                return "I have cancelled this booking request."
            result = await self.tools.execute(
                ToolRequest(
                    name="book_viewing",
                    arguments={
                        "listing_id": pending["listing_id"],
                        "at": pending["at"],
                        "name": pending["name"],
                        "phone": pending["phone"],
                        "confirmed": True,
                        "consent": True,
                    },
                )
            )
            pending.clear()
            if isinstance(result, Viewing):
                state.call.tools.append("book_viewing")
                state.call.lead_score = "hot"
                return f"Your viewing is booked. The reference is {result.id}."
            state.call.tools.append("book_viewing_failed")
            return str(result)
        if stage == "sms_phone":
            if not re.fullmatch(r"\+\d{8,15}", text.strip()):
                return "Please give the phone number with its country code."
            pending["phone"] = text.strip()
            pending["stage"] = "sms_confirm"
            return f"May I send the shortlist by SMS to {pending['phone']}?"
        if stage == "sms_confirm":
            if lower in {"yes", "yes please", "confirm"}:
                result = await self.tools.execute(
                    ToolRequest(
                        name="send_sms_summary",
                        arguments={
                            "phone": pending["phone"],
                            "listing_ids": state.shortlist,
                            "consent": True,
                        },
                    )
                )
                state.call.tools.append("send_sms_summary")
                pending.clear()
                if isinstance(result, str) and result.startswith("SMS was not sent"):
                    return result
                return "The shortlist has been sent by SMS."
            pending.clear()
            return "I will not send an SMS."
        if "book" in lower and "viewing" in lower:
            if not state.shortlist:
                return "Please find a property first so we can book a viewing."
            index = 1 if "second" in lower else 2 if "third" in lower else 0
            if index >= len(state.shortlist):
                return "That property is not in your shortlist."
            pending.update(stage="viewing_time", listing_id=state.shortlist[index])
            return "What date and time would you like? Use the form 2028-01-05 10:00."
        if any(word in lower for word in ("send sms", "send a text", "text me", "send summary")):
            if not state.shortlist:
                return "Please choose a property before requesting a text summary."
            pending["stage"] = "sms_phone"
            return "What phone number should receive the shortlist?"
        return None

    async def respond(self, message: Message) -> Reply:
        if self.settings.provider_mode == "live":
            session_id = message.session_id or str(uuid4())
            message = message.model_copy(update={"session_id": session_id})
            text = "".join([part async for part in self.stream_response(message)])
            state = await self._session(session_id)
            return Reply(
                session_id=session_id,
                text=text,
                listing_ids=state.shortlist,
                sources=state.call.sources,
                handoff=state.call.handoff,
            )
        started = perf_counter()
        state = await self._session(message.session_id)
        state.turns += 1
        state.call.transcript.append(TranscriptLine(role="caller", text=message.text))
        text = message.text
        lower = text.casefold()
        sources: list[str] = []
        listing_ids: list[str] = []
        handoff = False
        retrieval = 0.0
        action_reply = await self._action(state, text) if state.turns <= 30 else None
        if action_reply is not None:
            response = action_reply
        elif state.turns > 30:
            response = "This session has reached its turn limit. Please start a new conversation."
        elif any(word in lower for word in ("human", "agent please", "person", "transfer")):
            handoff = True
            state.call.handoff = True
            state.call.handoff_reason = text
            state.call.tools.append("transfer_to_human")
            response = (
                "I recorded a request for a human advisor. "
                "No call is placed while the Twilio number is unset."
            )
        elif any(
            phrase in lower
            for phrase in (
                "guarantee a profit",
                "my exact",
                "definitely be approved",
                "in five years",
                "not been listed",
                "exact lending",
                "court rule",
                "unbuilt tower",
                "not signed",
                "exact fee for my",
                "exact commission",
            )
        ):
            response = "I am not sure about that specific outcome. I can connect you to an advisor."
            handoff = True
            state.call.handoff = True
            state.call.handoff_reason = text
            state.call.handoff_reason = text
        elif any(
            word in lower
            for word in (
                "ejari",
                "deposit",
                "cheque",
                "fee",
                "commission",
                "mortgage",
                "service charge",
                "freehold",
                "visa",
                "off plan",
                "notice",
                "rental index",
                "guide",
                "where can i read about",
                "can you tell me about",
                "summarize",
            )
        ):
            mark = perf_counter()
            evidence = await self.services.knowledge.search(text)
            retrieval = elapsed_ms(mark)
            state.call.tools.append("search_knowledge_base")
            if evidence and evidence[0].score >= 0.25:
                best = evidence[0].section
                sources = [f"{best.id} · {best.source}"]
                state.call.sources.extend(sources)
                response = f"{best.text} Source {best.id}, {best.source}."
                state.call.intent = "knowledge"
            else:
                response = (
                    "I am not sure from the available sources. I can connect you to an advisor."
                )
                handoff = True
        elif re.search(r"\b(first|second|third|1st|2nd|3rd)\b", lower) and state.shortlist:
            position = next(
                i
                for i, terms in enumerate((("first", "1st"), ("second", "2nd"), ("third", "3rd")))
                if any(term in lower for term in terms)
            )
            item = (
                await self.services.store.listing(state.shortlist[position])
                if position < len(state.shortlist)
                else None
            )
            if item:
                listing_ids = [item.id]
                response = f"{item.title}. {item.description} Reference {item.id}."
            else:
                response = "That option is not in the current shortlist."
            state.call.tools.append("get_listing_details")
        elif re.search(
            r"\b(property|properties|home|homes|apartment|villa|townhouse|studio|"
            r"rent|buy|bedroom|bedrooms|cheaper|marina|jvc|downtown|business bay|"
            r"jlt|palm|hills|ranches)\b",
            lower,
        ):
            state.criteria = extract_criteria(text, state.criteria)
            if "cheaper" in lower and state.shortlist:
                previous = await self.services.store.listing(state.shortlist[0])
                if previous:
                    state.criteria.max_budget = max(0, int(previous.price_aed * 0.95))
            mark = perf_counter()
            result = await self.services.listings.search(state.criteria, text)
            retrieval = elapsed_ms(mark)
            state.call.tools.append("search_listings")
            state.call.intent = "property_search"
            listing_ids = [item.id for item in result.listings]
            state.shortlist = listing_ids
            if result.listings:
                parts = [
                    f"{item.title}, AED {item.price_aed:,}"
                    f"{' per year' if item.transaction == 'rent' else ''}, "
                    f"reference {item.id}"
                    for item in result.listings
                ]
                response = "I found " + ". ".join(parts) + "."
                if result.relaxed:
                    response += f" I relaxed {result.relaxed} to find these options."
            else:
                response = "I couldn’t find a match. Which requirement would you like to change?"
        else:
            response = (
                "I can help you find Dubai homes or answer questions from our property guides. "
                "What are you looking for?"
            )
        state.call.criteria = state.criteria
        state.call.handoff = state.call.handoff or handoff
        state.call.transcript.append(TranscriptLine(role="advisor", text=response))
        state.call.metrics.append(TurnMetrics(retrieval_ms=retrieval, total_ms=elapsed_ms(started)))
        state.call.summary = (
            f"{state.call.intent.replace('_', ' ')} conversation, {state.turns} turn(s)."
        )
        if state.call.lead_score != "hot":
            state.call.lead_score = "warm" if state.shortlist else "cold"
        await self.services.store.save_call(state.call)
        await self._save_session(state)
        return Reply(
            session_id=state.id,
            text=response,
            listing_ids=listing_ids,
            sources=sources,
            handoff=handoff,
        )

    async def stream_response(self, message: Message) -> AsyncIterator[str]:
        """Yield text as the model produces it, with tool results in the conversation."""
        if self.settings.provider_mode == "mock":
            yield (await self.respond(message)).text
            return
        started = perf_counter()
        session_id = message.session_id or str(uuid4())
        state = await self._session(session_id)
        state.turns += 1
        state.call.transcript.append(TranscriptLine(role="caller", text=message.text))
        if state.turns > 30:
            yield "This conversation has reached its turn limit."
            return
        model = OpenAIChat(
            self.settings.openai_api_key.get_secret_value(), self.settings.chat_model
        )
        names = (
            "search_listings",
            "get_listing_details",
            "search_knowledge_base",
            "save_lead_requirements",
            "check_viewing_slots",
            "book_viewing",
            "reschedule_viewing",
            "cancel_viewing",
            "send_sms_summary",
            "transfer_to_human",
            "end_call",
        )
        tools = [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": name.replace("_", " "),
                    "parameters": ToolArgs.model_json_schema(),
                },
            }
            for name in names
        ]
        messages: list[dict[str, object]] = [
            {
                "role": "system",
                "content": (
                    "You are a friendly Skyline Properties Dubai advisor. Keep replies short. "
                    "Use the provided tools for listings and property guidance. Cite the source "
                    "section for guidance. If evidence is weak, say so and offer a human advisor. "
                    "Never invent prices, availability, fees or legal outcomes. Confirm the date, "
                    "time, name and phone before booking. Ask for consent before saving contact "
                    "details or sending SMS. Ask one question at a time."
                ),
            }
        ]
        for line in state.call.transcript[-12:]:
            messages.append(
                {"role": "user" if line.role == "caller" else "assistant", "content": line.text}
            )
        output: list[str] = []
        first_ms = 0.0
        try:
            for _ in range(5):
                calls = []
                round_text = ""
                async for event in model.stream(messages, tools):
                    if event.text:
                        if not output:
                            first_ms = elapsed_ms(started)
                        output.append(event.text)
                        round_text += event.text
                        yield event.text
                    if event.call_id:
                        calls.append(event)
                if not calls:
                    break
                messages.append(
                    {
                        "role": "assistant",
                        "content": round_text or None,
                        "tool_calls": [
                            {
                                "id": call.call_id,
                                "type": "function",
                                "function": {"name": call.name, "arguments": call.arguments},
                            }
                            for call in calls
                        ],
                    }
                )
                for call in calls:
                    try:
                        request = ToolRequest.model_validate(
                            {"name": call.name, "arguments": json.loads(call.arguments or "{}")}
                        )
                        result = await self.tools.execute(request)
                        state.call.tools.append(request.name)
                        if isinstance(result, SearchResult):
                            state.shortlist = [item.id for item in result.listings]
                            state.call.intent = "property_search"
                        if isinstance(result, list) and result and isinstance(result[0], Evidence):
                            state.call.sources.extend(
                                f"{e.section.id} · {e.section.source}" for e in result
                            )
                            state.call.intent = "knowledge"
                        if request.name == "transfer_to_human":
                            state.call.handoff = True
                            if isinstance(result, dict):
                                state.call.handoff_reason = str(
                                    result.get("reason") or "Caller requested a person"
                                )
                        payload = json.dumps(
                            result,
                            default=lambda obj: (
                                obj.model_dump(mode="json")
                                if isinstance(obj, BaseModel)
                                else str(obj)
                            ),
                        )
                    except (ValueError, TypeError) as exc:
                        payload = json.dumps({"error": str(exc)})
                    messages.append(
                        {"role": "tool", "tool_call_id": call.call_id, "content": payload}
                    )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 429:
                raise
            notice = (
                "OpenAI has no credits left on this API key, so I cannot write a live answer. "
                "Property search still works. Add credits in the OpenAI billing page, then restart."
            )
            output.append(notice)
            yield notice
        response = "".join(output)
        state.call.transcript.append(TranscriptLine(role="advisor", text=response))
        state.call.criteria = state.criteria
        state.call.metrics.append(TurnMetrics(llm_first_ms=first_ms, total_ms=elapsed_ms(started)))
        state.call.summary = f"{state.call.intent} conversation, {state.turns} turn(s)."
        state.call.lead_score = "warm" if state.shortlist else "cold"
        await self.services.store.save_call(state.call)
        await self._save_session(state)

    async def end(self, session_id: str) -> bool:
        value = await self.sessions.get(session_id)
        if value is None:
            return False
        state = Conversation.model_validate_json(value)
        await self.sessions.delete(session_id)
        state.call.ended_at = datetime.now(UTC)
        finalize(state.call)
        await self.services.store.save_call(state.call)
        return True

    async def audio_metrics(self, session_id: str, tts_ms: float, first_audio_ms: float) -> None:
        state = await self._session(session_id)
        if state.call.metrics:
            state.call.metrics[-1].tts_first_ms = tts_ms
            state.call.metrics[-1].total_ms = first_audio_ms
            await self.services.store.save_call(state.call)
            await self._save_session(state)
