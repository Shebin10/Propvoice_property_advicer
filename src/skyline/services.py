"""Application services shared by the website and conversation agent."""

from pathlib import Path
from time import perf_counter

from skyline.catalog import extract_criteria, synthetic_listings
from skyline.core.config import Settings
from skyline.domain import Criteria, SearchResult
from skyline.rag import (
    CohereReranker,
    Embedder,
    EmbeddingQuotaError,
    HashEmbedder,
    Index,
    KnowledgeService,
    LexicalReranker,
    MemoryIndex,
    OpenAIEmbedder,
    QdrantIndex,
    load_sections,
)
from skyline.storage import MemoryStore, PostgresStore, Store


class ListingService:
    def __init__(
        self, store: Store, index: Index, rerank: LexicalReranker | CohereReranker
    ) -> None:
        self.store = store
        self.index = index
        self.rerank = rerank

    async def search(self, criteria: Criteria, query: str = "") -> SearchResult:
        candidates = await self.store.listings(criteria)
        relaxed = None
        if not candidates and criteria.amenities:
            relaxed = "required amenities"
            criteria = criteria.model_copy(update={"amenities": []})
            candidates = await self.store.listings(criteria)
        if not candidates and criteria.furnished is not None:
            relaxed = "required amenities and furnishing" if relaxed else "furnishing"
            criteria = criteria.model_copy(update={"furnished": None})
            candidates = await self.store.listings(criteria)
        if not candidates:
            return SearchResult(listings=[], relaxed=relaxed)
        phrase = query or " ".join(str(value) for value in criteria.model_dump().values() if value)
        by_id = {item.id: item for item in candidates}
        ids = await self.index.search("listings", phrase, allowed=set(by_id))
        ranked = [by_id[key] for key in ids if key in by_id]
        order = await self.rerank.rank(phrase, [item.description for item in ranked])
        return SearchResult(listings=[ranked[i] for i in order[:3]], relaxed=relaxed)


class Services:
    def __init__(
        self,
        store: Store,
        index: Index,
        knowledge: KnowledgeService,
        listings: ListingService,
        embedding: str,
    ) -> None:
        self.store = store
        self.index = index
        self.knowledge = knowledge
        self.listings = listings
        self.embedding = embedding

    async def seed(self) -> None:
        await self.store.seed(synthetic_listings())

    async def ingest(self, data_dir: Path) -> None:
        listings = await self.store.listings(Criteria())
        await self.index.upsert(
            "listings",
            {item.id: item.description for item in listings},
            {item.id: item.model_dump(mode="json") for item in listings},
        )
        sections = load_sections(data_dir / "docs")
        await self.index.upsert(
            "knowledge",
            {section.id: section.title + " " + section.text for section in sections},
            {section.id: section.model_dump(mode="json") for section in sections},
        )
        self.knowledge.sections = {section.id: section for section in sections}


async def create_services(settings: Settings, initialize: bool = True) -> Services:
    store: Store = (
        PostgresStore(settings.database_url)
        if settings.storage_mode == "postgres"
        else MemoryStore()
    )
    embedder = await choose_embedder(settings)
    index: Index = (
        QdrantIndex(settings.qdrant_url, embedder)
        if settings.search_mode == "qdrant"
        else MemoryIndex(embedder)
    )
    reranker = (
        CohereReranker(settings.cohere_api_key.get_secret_value())
        if settings.provider_mode == "live" and settings.cohere_api_key.get_secret_value()
        else LexicalReranker()
    )
    sections = load_sections(Path(settings.data_dir) / "docs")
    knowledge = KnowledgeService(sections, index, reranker)
    embedding = "openai" if isinstance(embedder, OpenAIEmbedder) else "local"
    services = Services(store, index, knowledge, ListingService(store, index, reranker), embedding)
    if initialize:
        await ensure_data(settings, services)
    return services


async def choose_embedder(settings: Settings) -> Embedder:
    """Use OpenAI vectors when the account can pay for them."""
    if settings.provider_mode != "live":
        return HashEmbedder()
    live = OpenAIEmbedder(settings.openai_api_key.get_secret_value(), settings.embedding_model)
    try:
        await live.embed(["ready"])
    except EmbeddingQuotaError:
        print(
            "OpenAI has no credits left. Search is using the local index until billing is added.",
            flush=True,
        )
        return HashEmbedder()
    return live


async def ensure_data(settings: Settings, services: Services) -> None:
    """Load listings and search data when this process is missing them."""
    if settings.storage_mode == "postgres":
        if not await services.store.listings(Criteria()):
            await services.seed()
    else:
        await services.seed()
    if settings.search_mode == "qdrant":
        index = services.index
        if not isinstance(index, QdrantIndex):
            return
        name = index.collection_name("listings")
        if await index.client.collection_exists(name):
            info = await index.client.get_collection(name)
            if info.points_count:
                return
    await services.ingest(Path(settings.data_dir))


def elapsed_ms(start: float) -> float:
    return round((perf_counter() - start) * 1000, 2)


__all__ = ["Services", "create_services", "elapsed_ms", "extract_criteria"]
