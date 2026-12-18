from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from skyline.catalog import extract_criteria, matches, synthetic_listings
from skyline.domain import Criteria
from skyline.main import app
from skyline.rag import HashEmbedder, MemoryIndex, load_sections


def test_spoken_criteria_and_catalog() -> None:
    criteria = extract_criteria("two-bedroom apartment in JVC for rent under 150k")
    assert criteria.area == "JVC"
    assert criteria.bedrooms == 2
    assert criteria.max_budget == 150000
    assert criteria.transaction == "rent"
    assert len(synthetic_listings()) == 300
    assert all(matches(item, criteria) for item in synthetic_listings() if matches(item, criteria))
    assert extract_criteria("buy under one point two million").max_budget == 1_200_000
    assert extract_criteria("rent under one hundred and forty thousand").max_budget == 140_000


def test_sections_have_sources() -> None:
    sections = load_sections(Path("data/docs"))
    assert len(sections) >= 20
    assert all(section.id and section.source for section in sections)


async def test_hybrid_index_returns_relevant_document() -> None:
    index = MemoryIndex(HashEmbedder())
    await index.upsert("docs", {"a": "Ejari tenancy registration", "b": "Villa garden parking"})
    assert (await index.search("docs", "Ejari registration"))[0] == "a"


def test_advisor_search_refine_and_booking() -> None:
    with TestClient(app) as client:
        result = client.post("/api/advisor", json={"text": "2 bedroom apartment in JVC for rent"})
        assert result.status_code == 200
        reply = result.json()
        assert reply["listing_ids"]
        session = reply["session_id"]
        detail = client.post(
            "/api/advisor", json={"text": "Tell me about the second one", "session_id": session}
        )
        assert detail.status_code == 200
        listing = reply["listing_ids"][0]
        booking = client.post(
            "/api/tools",
            json={
                "name": "book_viewing",
                "arguments": {
                    "listing_id": listing,
                    "at": datetime(2028, 1, 5, 10, tzinfo=UTC).isoformat(),
                    "name": "Example Caller",
                    "phone": "+971500000000",
                    "confirmed": True,
                    "consent": True,
                },
            },
        )
        assert booking.status_code == 200
        assert booking.json()["status"] == "booked"
        assert len(client.get("/api/viewings").json()) == 1
        assert client.post(f"/api/advisor/{session}/end").json()["ended"]


def test_grounded_knowledge_and_relaxation() -> None:
    with TestClient(app) as client:
        reply = client.post("/api/advisor", json={"text": "What is Ejari registration?"}).json()
        assert reply["sources"]
        result = client.post(
            "/api/listings/search",
            json=Criteria(area="JVC", bedrooms=2, amenities=["unavailable amenity"]).model_dump(
                mode="json"
            ),
        ).json()
        assert result["relaxed"] == "required amenities"
        assert result["listings"]
