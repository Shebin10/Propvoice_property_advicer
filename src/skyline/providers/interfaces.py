"""Provider contracts used to keep external services replaceable and testable."""

from collections.abc import AsyncIterator, Sequence
from typing import Protocol


class SpeechToText(Protocol):
    async def transcribe(self, audio: bytes) -> str: ...


class TextToSpeech(Protocol):
    async def synthesize(self, text: str) -> bytes: ...


class LanguageModel(Protocol):
    async def stream(self, prompt: str) -> AsyncIterator[str]: ...


class Embedder(Protocol):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class Reranker(Protocol):
    async def rerank(self, query: str, documents: Sequence[str]) -> list[int]: ...


class SmsSender(Protocol):
    async def send(self, phone: str, body: str) -> str: ...
