"""Media Streams shaped local simulator and speech pipeline."""

import asyncio
import base64
import binascii
import re
from collections.abc import AsyncIterator
from time import perf_counter
from uuid import uuid4
from xml.etree.ElementTree import Element, SubElement, tostring

import httpx
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from skyline.agent import Advisor, Message
from skyline.core.config import get_settings
from skyline.domain import CallRecord
from skyline.providers.live import (
    DeepgramSTT,
    FallbackSTT,
    MockSTT,
    MockTTS,
    OpenAITTS,
    StreamingSTT,
    StreamingTTS,
    WhisperSTT,
    media_payload,
    transcribe_deepgram,
    transcribe_wav,
)
from skyline.services import elapsed_ms

router = APIRouter()


@router.post("/api/voice/transcribe")
async def transcribe_recording(request: Request) -> dict[str, str]:
    """Transcribe a WAV recording when live speech is configured."""
    settings = get_settings()
    openai_key = settings.openai_api_key.get_secret_value()
    deepgram_key = settings.deepgram_api_key.get_secret_value()
    if settings.provider_mode != "live" or not (openai_key or deepgram_key):
        raise HTTPException(503, "Recording transcription requires live speech configuration.")
    audio = await request.body()
    if len(audio) > 20_000_000 or not (audio[:4] == b"RIFF" and audio[8:12] == b"WAVE"):
        raise HTTPException(400, "Please provide a WAV recording under 20 MB.")
    try:
        text = (
            await transcribe_deepgram(deepgram_key, audio)
            if deepgram_key
            else await transcribe_wav(openai_key, audio)
        )
        return {"text": text}
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Speech transcription is unavailable.") from exc


SMALL = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def number_words(number: int) -> str:
    if number < 20:
        return SMALL[number]
    if number < 100:
        return TENS[number // 10] + (" " + SMALL[number % 10] if number % 10 else "")
    for scale, label in ((1_000_000, "million"), (1000, "thousand"), (100, "hundred")):
        if number >= scale:
            return (
                number_words(number // scale)
                + " "
                + label
                + (" " + number_words(number % scale) if number % scale else "")
            )
    return str(number)


def voice_text(text: str) -> str:
    text = re.sub(
        r"\bAED\s*([\d,]+)",
        lambda match: number_words(int(match.group(1).replace(",", ""))) + " dirhams",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\bSKY-(\d+)\b",
        lambda match: "Skyline " + " ".join(SMALL[int(digit)] for digit in match.group(1)),
        text,
    )
    return re.sub(
        r"\+\d{8,15}",
        lambda match: "plus " + " ".join(SMALL[int(d)] for d in match.group()[1:]),
        text,
    )


@router.post("/voice/incoming")
async def incoming() -> Response:
    """Tell Twilio to open a media stream for this call."""
    settings = get_settings()
    response = Element("Response")
    connect = SubElement(response, "Connect")
    SubElement(connect, "Stream", url=f"wss://{settings.public_host}/ws/media")
    return Response(tostring(response, encoding="unicode"), media_type="application/xml")


def speech_providers() -> tuple[StreamingSTT, StreamingTTS]:
    settings = get_settings()
    if settings.provider_mode == "mock":
        return MockSTT(), MockTTS()
    whisper = WhisperSTT(settings.openai_api_key.get_secret_value())
    stt: StreamingSTT = (
        FallbackSTT(DeepgramSTT(settings.deepgram_api_key.get_secret_value()), whisper)
        if settings.deepgram_api_key.get_secret_value()
        else whisper
    )
    return stt, OpenAITTS(settings.openai_api_key.get_secret_value(), settings.tts_model)


async def sentences(parts: AsyncIterator[str]) -> AsyncIterator[str]:
    buffer = ""
    async for part in parts:
        buffer += part
        while match := re.search(r"[.!?](?:\s|$)", buffer):
            sentence, buffer = buffer[: match.end()].strip(), buffer[match.end() :]
            if sentence:
                yield sentence
    if buffer.strip():
        yield buffer.strip()


@router.websocket("/ws/media")
async def media_socket(socket: WebSocket) -> None:
    """Run a Twilio-shaped media stream with mock or live speech."""
    await socket.accept()
    advisor: Advisor = socket.app.state.advisor
    stt, tts = speech_providers()
    queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=50)
    send_lock = asyncio.Lock()
    marks: dict[str, asyncio.Event] = {}
    stream_id = ""
    session_id = ""
    listener: asyncio.Task[None] | None = None
    playback: asyncio.Task[None] | None = None

    async def send(payload: dict[str, object]) -> None:
        async with send_lock:
            await socket.send_json(payload)

    async def audio_input() -> AsyncIterator[bytes]:
        while (chunk := await queue.get()) is not None:
            yield chunk

    async def speak(parts: AsyncIterator[str], started: float) -> None:
        first = True
        async for sentence in sentences(parts):
            tts_start = perf_counter()
            async for chunk in tts.audio(voice_text(sentence)):
                if first:
                    first = False
                    if session_id:
                        await advisor.audio_metrics(
                            session_id, elapsed_ms(tts_start), elapsed_ms(started)
                        )
                for offset in range(0, len(chunk), 160):
                    frame = chunk[offset : offset + 160]
                    await send(
                        {
                            "event": "media",
                            "streamSid": stream_id,
                            "media": {"payload": media_payload(frame)},
                        }
                    )
                    await asyncio.sleep(len(frame) / 8000)
            name = str(uuid4())
            event = marks[name] = asyncio.Event()
            await send({"event": "mark", "streamSid": stream_id, "mark": {"name": name}})
            try:
                await asyncio.wait_for(event.wait(), timeout=5)
            except TimeoutError:
                pass
            finally:
                marks.pop(name, None)

    async def respond(text: str) -> AsyncIterator[str]:
        async for part in advisor.stream_response(Message(session_id=session_id, text=text)):
            yield part

    async def cancel_playback() -> None:
        nonlocal playback
        if playback and not playback.done():
            playback.cancel()
            await asyncio.gather(playback, return_exceptions=True)
            await send({"event": "clear", "streamSid": stream_id})
        playback = None

    async def listen() -> None:
        nonlocal playback
        async for event in stt.events(audio_input()):
            if event.kind == "start":
                await cancel_playback()
            elif event.kind == "interim":
                await send({"event": "transcript", "text": event.text, "final": False})
            elif event.kind == "final":
                await send({"event": "transcript", "text": event.text, "final": True})
                playback = asyncio.create_task(speak(respond(event.text), perf_counter()))

    async def greeting() -> AsyncIterator[str]:
        yield "Hello, thanks for calling Skyline Properties Dubai. How can I help?"

    try:
        while True:
            data = await asyncio.wait_for(socket.receive_json(), timeout=60)
            event = data.get("event")
            if event == "start" and not stream_id:
                start = data.get("start", {})
                stream_id = str(start.get("streamSid") or data.get("streamSid") or "")
                session_id = str(start.get("callSid") or uuid4())
                listener = asyncio.create_task(listen())
                playback = asyncio.create_task(speak(greeting(), perf_counter()))
            elif event in {"media", "text"} and stream_id:
                if event == "text":
                    chunk = str(data.get("text", "")).encode()
                else:
                    try:
                        chunk = base64.b64decode(data["media"]["payload"], validate=True)
                    except (KeyError, ValueError, binascii.Error):
                        continue
                if queue.full():
                    queue.get_nowait()
                queue.put_nowait(chunk)
            elif event == "mark":
                mark = marks.get(str(data.get("mark", {}).get("name", "")))
                if mark:
                    mark.set()
            elif event == "stop":
                break
    except (WebSocketDisconnect, TimeoutError):
        pass
    finally:
        for task in (listener, playback):
            if task:
                task.cancel()
        await asyncio.gather(
            *(task for task in (listener, playback) if task), return_exceptions=True
        )
        if session_id and not await advisor.end(session_id):
            call = CallRecord(id=session_id)
            call.ended_at = call.started_at
            await advisor.services.store.save_call(call)
