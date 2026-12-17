"""Deterministic offline provider fakes for development and CI."""

from collections.abc import AsyncIterator, Sequence


class FakeSpeechToText:
    async def transcribe(self, audio: bytes) -> str:
        del audio
        return ""


class FakeTextToSpeech:
    async def synthesize(self, text: str) -> bytes:
        return text.encode("utf-8")


class FakeLanguageModel:
    async def stream(self, prompt: str) -> AsyncIterator[str]:
        del prompt
        yield "Hello, thanks for calling Skyline Properties Dubai. How can I help?"


class FakeEmbedder:
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[float(len(text)), 0.0, 0.0] for text in texts]


class FakeReranker:
    async def rerank(self, query: str, documents: Sequence[str]) -> list[int]:
        del query
        return list(range(len(documents)))


class FakeSmsSender:
    async def send(self, phone: str, body: str) -> str:
        del phone, body
        return "mock-message-id"
