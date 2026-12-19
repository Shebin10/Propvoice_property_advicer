"""Streaming OpenAI chat and speech adapters, and Deepgram speech recognition."""

import asyncio
import base64
import io
import json
import struct
import wave
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from urllib.parse import urlencode

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from skyline.catalog import AREAS


@dataclass(frozen=True)
class SpeechEvent:
    kind: Literal["start", "interim", "final"]
    text: str = ""


class StreamingSTT(Protocol):
    def events(self, audio: AsyncIterator[bytes]) -> AsyncIterator[SpeechEvent]: ...


class StreamingTTS(Protocol):
    def audio(self, text: str) -> AsyncIterator[bytes]: ...


def mulaw_to_pcm(data: bytes) -> bytes:
    samples = []
    for value in data:
        value = (~value) & 255
        sample = (((value & 15) << 3) + 132) << ((value >> 4) & 7)
        sample -= 132
        samples.append(-sample if value & 128 else sample)
    return struct.pack(f"<{len(samples)}h", *samples)


def pcm_to_mulaw(pcm: bytes) -> bytes:
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    output = bytearray()
    for sample in samples:
        sign = 128 if sample < 0 else 0
        magnitude = min(abs(sample), 32635) + 132
        exponent = max(0, min(7, magnitude.bit_length() - 8))
        mantissa = (magnitude >> (exponent + 3)) & 15
        output.append((~(sign | (exponent << 4) | mantissa)) & 255)
    return bytes(output)


class Pcm24ToMulaw8:
    """Convert streaming 24 kHz mono PCM to 8 kHz mu-law."""

    def __init__(self) -> None:
        self.remainder = b""

    def feed(self, chunk: bytes) -> bytes:
        data = self.remainder + chunk
        size = len(data) - len(data) % 6
        self.remainder = data[size:]
        samples = struct.unpack(f"<{size // 2}h", data[:size])
        reduced = [sum(samples[i : i + 3]) // 3 for i in range(0, len(samples), 3)]
        return pcm_to_mulaw(struct.pack(f"<{len(reduced)}h", *reduced))


class MockSTT:
    """The simulator sends UTF-8 text in place of microphone audio."""

    async def events(self, audio: AsyncIterator[bytes]) -> AsyncIterator[SpeechEvent]:
        async for chunk in audio:
            text = chunk.decode("utf-8", errors="ignore").strip()
            if text:
                yield SpeechEvent("start")
                yield SpeechEvent("final", text)


class MockTTS:
    async def audio(self, text: str) -> AsyncIterator[bytes]:
        for _ in range(min(100, max(1, len(text) // 3))):
            yield b"\xff" * 160
            await asyncio.sleep(0)


class DeepgramSTT:
    def __init__(self, key: str) -> None:
        self.key = key

    async def events(self, audio: AsyncIterator[bytes]) -> AsyncIterator[SpeechEvent]:
        params: list[tuple[str, str]] = [
            ("model", "nova-3"),
            ("language", "en"),
            ("encoding", "mulaw"),
            ("sample_rate", "8000"),
            ("channels", "1"),
            ("interim_results", "true"),
            ("endpointing", "350"),
            ("vad_events", "true"),
        ]
        params.extend(("keyterm", area) for area in AREAS)
        url = "wss://api.deepgram.com/v1/listen?" + urlencode(params)
        async with connect(url, additional_headers={"Authorization": f"Token {self.key}"}) as ws:

            async def send_audio() -> None:
                async for chunk in audio:
                    await ws.send(chunk)
                await ws.send(json.dumps({"type": "CloseStream"}))

            sender = asyncio.create_task(send_audio())
            final_parts: list[str] = []
            try:
                async for raw in ws:
                    data = json.loads(raw)
                    if data.get("type") == "SpeechStarted":
                        yield SpeechEvent("start")
                    if data.get("type") != "Results":
                        continue
                    text = data["channel"]["alternatives"][0].get("transcript", "").strip()
                    if text and data.get("is_final"):
                        final_parts.append(text)
                    elif text:
                        yield SpeechEvent("interim", text)
                    if data.get("speech_final") and final_parts:
                        yield SpeechEvent("final", " ".join(final_parts))
                        final_parts.clear()
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)


class WhisperSTT:
    """Utterance based fallback for a stream of 8 kHz mu-law frames."""

    def __init__(self, key: str) -> None:
        self.key = key

    async def _transcribe(self, data: bytes) -> str:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(mulaw_to_pcm(data))
        return await transcribe_wav(self.key, buffer.getvalue())

    async def events(self, audio: AsyncIterator[bytes]) -> AsyncIterator[SpeechEvent]:
        frames = bytearray()
        silence = 0
        async for chunk in audio:
            pcm = mulaw_to_pcm(chunk)
            samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
            speaking = bool(samples) and sum(abs(s) for s in samples) / len(samples) > 350
            if speaking and not frames:
                yield SpeechEvent("start")
            if speaking or frames:
                frames.extend(chunk)
                silence = 0 if speaking else silence + len(chunk)
            if frames and (silence >= 6400 or len(frames) >= 240000):
                text = await self._transcribe(bytes(frames))
                if text:
                    yield SpeechEvent("final", text)
                frames.clear()
                silence = 0
        if frames:
            text = await self._transcribe(bytes(frames))
            if text:
                yield SpeechEvent("final", text)


async def transcribe_deepgram(key: str, audio: bytes) -> str:
    """Transcribe a browser recording with Deepgram."""
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            "https://api.deepgram.com/v1/listen",
            params={"model": "nova-3", "language": "en", "smart_format": "true"},
            headers={"Authorization": f"Token {key}", "Content-Type": "audio/wav"},
            content=audio,
        )
        response.raise_for_status()
        channels = response.json()["results"]["channels"]
        return str(channels[0]["alternatives"][0]["transcript"]).strip()


async def transcribe_wav(key: str, audio: bytes) -> str:
    """Transcribe a browser recording in WAV format."""
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            data={"model": "whisper-1", "language": "en"},
            files={"file": ("speech.wav", audio, "audio/wav")},
        )
        response.raise_for_status()
        return str(response.json()["text"]).strip()


class FallbackSTT:
    """Replay the current utterance to the fallback if streaming recognition stops."""

    def __init__(self, primary: StreamingSTT, fallback: StreamingSTT) -> None:
        self.primary = primary
        self.fallback = fallback

    async def events(self, audio: AsyncIterator[bytes]) -> AsyncIterator[SpeechEvent]:
        recent: deque[bytes] = deque(maxlen=1500)

        async def tapped() -> AsyncIterator[bytes]:
            async for chunk in audio:
                recent.append(chunk)
                yield chunk

        try:
            async for event in self.primary.events(tapped()):
                if event.kind == "final":
                    recent.clear()
                yield event
        except (OSError, TimeoutError, WebSocketException, httpx.HTTPError):

            async def replay() -> AsyncIterator[bytes]:
                for chunk in recent:
                    yield chunk
                async for chunk in audio:
                    yield chunk

            async for event in self.fallback.events(replay()):
                yield event


class OpenAITTS:
    def __init__(self, key: str, model: str) -> None:
        self.key, self.model = key, model

    async def audio(self, text: str) -> AsyncIterator[bytes]:
        converter = Pcm24ToMulaw8()
        async with httpx.AsyncClient(timeout=45) as client:
            async with client.stream(
                "POST",
                "https://api.openai.com/v1/audio/speech",
                headers={"Authorization": f"Bearer {self.key}"},
                json={
                    "model": self.model,
                    "voice": "alloy",
                    "input": text,
                    "response_format": "pcm",
                },
            ) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes():
                    converted = converter.feed(chunk)
                    if converted:
                        yield converted


@dataclass(frozen=True)
class ModelEvent:
    text: str = ""
    call_id: str = ""
    name: str = ""
    arguments: str = ""


class OpenAIChat:
    def __init__(self, key: str, model: str) -> None:
        self.key, self.model = key, model

    async def stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AsyncIterator[ModelEvent]:
        calls: dict[int, dict[str, str]] = {}
        async with httpx.AsyncClient(timeout=60) as client:
            async with client.stream(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.key}"},
                json={"model": self.model, "messages": messages, "tools": tools, "stream": True},
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data: ") or line == "data: [DONE]":
                        continue
                    data: Any = json.loads(line[6:])
                    choices = data.get("choices", [])
                    if not choices:
                        continue
                    delta = choices[0].get("delta", {})
                    if delta.get("content"):
                        yield ModelEvent(text=delta["content"])
                    for part in delta.get("tool_calls", []):
                        call = calls.setdefault(part["index"], {"id": "", "name": "", "args": ""})
                        call["id"] += part.get("id") or ""
                        function = part.get("function") or {}
                        call["name"] += function.get("name") or ""
                        call["args"] += function.get("arguments") or ""
        for call in calls.values():
            yield ModelEvent(call_id=call["id"], name=call["name"], arguments=call["args"])


def media_payload(audio: bytes) -> str:
    return base64.b64encode(audio).decode("ascii")
