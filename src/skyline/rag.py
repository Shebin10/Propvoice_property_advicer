"""Section aware document ingestion and hybrid retrieval."""

import asyncio
import math
import re
import zlib
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol
from uuid import NAMESPACE_URL, uuid5

import httpx
from pypdf import PdfReader
from qdrant_client import AsyncQdrantClient, models

from skyline.domain import Evidence, Section

STOP_WORDS = {
    "a",
    "an",
    "the",
    "in",
    "of",
    "to",
    "for",
    "and",
    "is",
    "what",
    "my",
    "does",
    "guide",
    "say",
    "explain",
    "using",
    "tell",
    "read",
    "summarize",
    "caller",
    "about",
    "can",
    "me",
    "where",
}
SYNONYMS = {"flat": "apartment", "renting": "rent", "fees": "fee", "cheques": "cheque"}


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.casefold())
    return [SYNONYMS.get(word, word) for word in words if word not in STOP_WORDS]


def token_id(word: str) -> int:
    return zlib.crc32(word.encode()) % 1_000_000


def sparse(text: str) -> tuple[list[int], list[float]]:
    counts: Counter[int] = Counter(token_id(word) for word in tokens(text))
    pairs = sorted(counts.items())
    return [key for key, _ in pairs], [1.0 + math.log(value) for _, value in pairs]


class Embedder(Protocol):
    dimension: int

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class HashEmbedder:
    """Deterministic local text vectors for offline retrieval."""

    dimension = 128

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        result = []
        for text in texts:
            vector = [0.0] * self.dimension
            for word in tokens(text):
                vector[token_id(word) % self.dimension] += 1
            norm = math.sqrt(sum(value * value for value in vector)) or 1
            result.append([value / norm for value in vector])
        return result


class EmbeddingQuotaError(Exception):
    """The embedding account has no remaining credits."""


class OpenAIEmbedder:
    dimension = 1536

    def __init__(self, key: str, model: str) -> None:
        self.key = key
        self.model = model

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        delay = 2.0
        async with httpx.AsyncClient(timeout=30) as client:
            for attempt in range(6):
                response = await client.post(
                    "https://api.openai.com/v1/embeddings",
                    headers={"Authorization": f"Bearer {self.key}"},
                    json={"model": self.model, "input": list(texts), "dimensions": self.dimension},
                )
                if response.status_code == 429:
                    exhausted = "insufficient_quota" in response.text
                    exhausted = exhausted or "credit_balance_exhausted" in response.text
                    if exhausted:
                        raise EmbeddingQuotaError(response.text)
                    if attempt == 5:
                        response.raise_for_status()
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 30)
                    continue
                response.raise_for_status()
                return [item["embedding"] for item in response.json()["data"]]
        raise RuntimeError("Embedding request was not completed.")


class Reranker(Protocol):
    async def rank(self, query: str, texts: Sequence[str]) -> list[int]: ...


class LexicalReranker:
    async def rank(self, query: str, texts: Sequence[str]) -> list[int]:
        words = set(tokens(query))
        return sorted(
            range(len(texts)),
            key=lambda i: len(words & set(tokens(texts[i]))) / max(1, len(words)),
            reverse=True,
        )


class CohereReranker:
    def __init__(self, key: str) -> None:
        self.key = key

    async def rank(self, query: str, texts: Sequence[str]) -> list[int]:
        if not texts:
            return []
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                "https://api.cohere.com/v2/rerank",
                headers={"Authorization": f"Bearer {self.key}"},
                json={"model": "rerank-v3.5", "query": query, "documents": list(texts)},
            )
            response.raise_for_status()
            return [int(item["index"]) for item in response.json()["results"]]


def load_sections(directory: Path) -> list[Section]:
    """Read numbered Markdown sections, plus plain text and PDF pages."""
    result: list[Section] = []
    for path in sorted(directory.glob("*")):
        if path.suffix.lower() == ".pdf":
            parts = [page.extract_text() or "" for page in PdfReader(path).pages]
            for i, part in enumerate(parts, 1):
                if part.strip():
                    result.append(
                        Section(
                            id=f"{path.stem}-{i}",
                            source=path.name,
                            topic=path.stem,
                            title=f"Page {i}",
                            text=part.strip(),
                        )
                    )
        elif path.suffix.lower() in {".md", ".txt"}:
            content = path.read_text(encoding="utf-8")
            chunks = re.split(r"(?m)^##\s+([^\n]+)\n", content)
            if len(chunks) == 1:
                if content.strip():
                    result.append(
                        Section(
                            id=path.stem,
                            source=path.name,
                            topic=path.stem,
                            title=path.stem,
                            text=content.strip(),
                        )
                    )
                continue
            for heading, body in zip(chunks[1::2], chunks[2::2], strict=True):
                identifier, _, title = heading.partition(" | ")
                source = re.search(r"(?m)^Source:\s*(.+)$", body)
                text = re.sub(r"(?m)^Source:\s*.+$", "", body).strip()
                result.append(
                    Section(
                        id=identifier.strip(),
                        source=source.group(1) if source else path.name,
                        topic=path.stem,
                        title=title,
                        text=text,
                    )
                )
    return result


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    denominator = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / denominator if denominator else 0


def reciprocal_rank(*rankings: list[str]) -> list[str]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, identifier in enumerate(ranking, 1):
            scores[identifier] = scores.get(identifier, 0) + 1 / (60 + rank)
    return sorted(scores, key=lambda identifier: scores[identifier], reverse=True)


class MemoryIndex:
    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder
        self.records: dict[str, dict[str, tuple[str, list[float]]]] = {}

    async def upsert(
        self,
        collection: str,
        entries: dict[str, str],
        metadata: dict[str, dict[str, object]] | None = None,
    ) -> None:
        del metadata
        vectors = await self.embedder.embed(list(entries.values()))
        self.records[collection] = {
            key: (text, vector)
            for (key, text), vector in zip(entries.items(), vectors, strict=True)
        }

    async def search(
        self,
        collection: str,
        query: str,
        limit: int = 20,
        allowed: set[str] | None = None,
        dense_only: bool = False,
    ) -> list[str]:
        records = self.records.get(collection, {})
        keys = [key for key in records if allowed is None or key in allowed]
        if not keys:
            return []
        vector = (await self.embedder.embed([query]))[0]
        dense = sorted(keys, key=lambda key: cosine(vector, records[key][1]), reverse=True)[:limit]
        if dense_only:
            return dense
        query_words = set(tokens(query))
        frequencies = {key: Counter(tokens(records[key][0])) for key in keys}
        average = sum(sum(count.values()) for count in frequencies.values()) / len(keys) or 1
        document_frequency = {
            word: sum(word in freq for freq in frequencies.values()) for word in query_words
        }

        def bm25(key: str) -> float:
            count = frequencies[key]
            length = sum(count.values())
            score = 0.0
            for word in query_words:
                df = document_frequency[word]
                idf = math.log(1 + (len(keys) - df + 0.5) / (df + 0.5))
                tf = count[word]
                score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / average))
            return score

        lexical = sorted(keys, key=bm25, reverse=True)[:limit]
        return reciprocal_rank(dense, lexical)[:limit]


class QdrantIndex:
    """Async Qdrant collections with named dense and sparse vectors."""

    def __init__(self, url: str, embedder: Embedder) -> None:
        self.client = AsyncQdrantClient(url=url)
        self.embedder = embedder

    def collection_name(self, collection: str) -> str:
        return f"skyline_{self.embedder.dimension}_{collection}"

    async def upsert(
        self,
        collection: str,
        entries: dict[str, str],
        metadata: dict[str, dict[str, object]] | None = None,
    ) -> None:
        collection = self.collection_name(collection)
        if not await self.client.collection_exists(collection):
            await self.client.create_collection(
                collection_name=collection,
                vectors_config={
                    "dense": models.VectorParams(
                        size=self.embedder.dimension, distance=models.Distance.COSINE
                    )
                },
                sparse_vectors_config={
                    "sparse": models.SparseVectorParams(modifier=models.Modifier.IDF)
                },
            )
        items = list(entries.items())
        for offset in range(0, len(items), 64):
            batch = items[offset : offset + 64]
            vectors = await self.embedder.embed([text for _, text in batch])
            points = []
            for (key, text), vector in zip(batch, vectors, strict=True):
                indices, values = sparse(text)
                points.append(
                    models.PointStruct(
                        id=str(uuid5(NAMESPACE_URL, f"skyline:{collection}:{key}")),
                        vector={
                            "dense": vector,
                            "sparse": models.SparseVector(indices=indices, values=values),
                        },
                        payload={"key": key, "text": text, **(metadata or {}).get(key, {})},
                    )
                )
            await self.client.upsert(collection_name=collection, points=points, wait=True)

    async def search(
        self,
        collection: str,
        query: str,
        limit: int = 20,
        allowed: set[str] | None = None,
        dense_only: bool = False,
    ) -> list[str]:
        collection = self.collection_name(collection)
        if allowed is not None and not allowed:
            return []
        vector = (await self.embedder.embed([query]))[0]
        condition = None
        if allowed is not None:
            condition = models.Filter(
                must=[models.FieldCondition(key="key", match=models.MatchAny(any=list(allowed)))]
            )
        if dense_only:
            result = await self.client.query_points(
                collection, query=vector, using="dense", query_filter=condition, limit=limit
            )
        else:
            indices, values = sparse(query)
            if not indices:
                return []
            result = await self.client.query_points(
                collection,
                prefetch=[
                    models.Prefetch(query=vector, using="dense", filter=condition, limit=limit),
                    models.Prefetch(
                        query=models.SparseVector(indices=indices, values=values),
                        using="sparse",
                        filter=condition,
                        limit=limit,
                    ),
                ],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                limit=limit,
            )
        return [str(point.payload["key"]) for point in result.points if point.payload]


Index = MemoryIndex | QdrantIndex


class KnowledgeService:
    def __init__(self, sections: list[Section], index: Index, reranker: Reranker) -> None:
        self.sections = {section.id: section for section in sections}
        self.index = index
        self.reranker = reranker

    async def search(self, query: str, topic: str | None = None) -> list[Evidence]:
        allowed = {
            key for key, section in self.sections.items() if topic is None or section.topic == topic
        }
        ids = await self.index.search("knowledge", query, allowed=allowed)
        sections = [self.sections[key] for key in ids if key in self.sections]
        order = await self.reranker.rank(
            query, [section.title + " " + section.text for section in sections]
        )
        order.sort(key=lambda i: sections[i].title.casefold() in query.casefold(), reverse=True)
        query_words = set(tokens(query))
        return [
            Evidence(
                section=sections[i],
                score=len(query_words & set(tokens(sections[i].title + " " + sections[i].text)))
                / max(1, len(query_words)),
            )
            for i in order[:3]
        ]
