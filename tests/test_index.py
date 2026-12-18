from qdrant_client import AsyncQdrantClient

from skyline.rag import HashEmbedder, QdrantIndex


async def test_qdrant_hybrid_index_locally() -> None:
    index = QdrantIndex("http://127.0.0.1:6333", HashEmbedder())
    await index.client.close()
    index.client = AsyncQdrantClient(location=":memory:")
    try:
        await index.upsert("knowledge", {"A": "Ejari tenancy registration", "B": "Villa parking"})
        assert (await index.search("knowledge", "Ejari registration", allowed={"A", "B"}))[0] == "A"
        assert await index.search("knowledge", "Ejari", allowed={"B"}) == ["B"]
    finally:
        await index.client.close()
