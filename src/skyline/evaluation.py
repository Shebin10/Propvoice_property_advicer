"""Offline retrieval, extraction, dialogue and latency evaluation."""

import json
import math
import statistics
from pathlib import Path
from time import perf_counter
from typing import Any

from skyline.agent import Advisor, Message
from skyline.catalog import extract_criteria, matches, synthetic_listings
from skyline.core.config import Settings
from skyline.domain import Criteria
from skyline.providers.live import MockTTS
from skyline.rag import LexicalReranker, MemoryIndex, load_sections
from skyline.services import create_services, elapsed_ms


def ranking_metrics(ranked: list[str], gold: set[str], k: int = 5) -> tuple[float, float, float]:
    top = ranked[:k]
    recall = len(set(top) & gold) / len(gold) if gold else 0
    reciprocal = next((1 / i for i, key in enumerate(top, 1) if key in gold), 0)
    dcg = sum((1 if key in gold else 0) / math.log2(i + 1) for i, key in enumerate(top, 1))
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(k, len(gold)) + 1))
    return recall, reciprocal, dcg / ideal if ideal else 0


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * fraction) - 1))]


def datasets() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    sections = load_sections(Path("data/docs"))
    variants = (
        "What does the guide say about {}?",
        "Explain {} using the property guide.",
        "Can you tell me about {}?",
        "Where can I read about {}?",
        "Summarize {} for a caller.",
    )
    knowledge = [
        {
            "query": template.format(section.title),
            "answer": section.text,
            "gold_sources": [section.id],
        }
        for template in variants
        for section in sections
    ][:90]
    unknowns = [
        "What will my exact mortgage rate be next Tuesday?",
        "Will this property guarantee a profit next year?",
        "What is the exact fee for my unregistered property?",
        "Will my residency application definitely be approved?",
        "What will the rental index say in five years?",
        "What is the price of a property that has not been listed?",
        "What is my personal bank's exact lending offer?",
        "Will a court rule in my favor?",
        "What is the future service charge for an unbuilt tower?",
        "What is the exact commission for a contract I have not signed?",
    ]
    knowledge.extend(
        {"query": query, "answer": "Insufficient evidence", "gold_sources": []}
        for query in unknowns
    )
    inventory = synthetic_listings()
    listing_queries = []
    for i in range(80):
        item = inventory[(i * 7) % len(inventory)]
        criteria = Criteria(
            area=item.area,
            type=item.type,
            bedrooms=item.bedrooms,
            transaction=item.transaction,
            max_budget=item.price_aed,
        )
        query = (
            f"Find a {item.bedrooms} bedroom {item.type} to {item.transaction} "
            f"in {item.area} under {item.price_aed:,} AED"
        )
        listing_queries.append(
            {
                "query": query,
                "criteria": criteria.model_dump(mode="json"),
                "gold_ids": [row.id for row in inventory if matches(row, criteria)],
            }
        )
    dialogues = [
        {
            "id": f"D{i + 1:02d}",
            "turns": [
                "Find homes to rent",
                "Tell me about the second one",
                "Book a viewing",
                f"2028-01-{i + 1:02d} 10:00",
                f"Example Caller {i + 1}",
                "+971500000000",
                "yes",
                "I want a human advisor",
            ],
            "expected_tools": [
                "search_listings",
                "get_listing_details",
                "check_viewing_slots",
                "book_viewing",
                "transfer_to_human",
            ],
        }
        for i in range(30)
    ]
    return knowledge, listing_queries, dialogues


def write_datasets(data: tuple[list[dict[str, Any]], ...]) -> None:
    folder = Path("eval")
    folder.mkdir(exist_ok=True)
    for name, rows in zip(("knowledge", "listings", "dialogues"), data, strict=True):
        (folder / f"{name}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
        )


async def evaluate(smoke: bool = False) -> str:
    data = datasets()
    if not smoke:
        write_datasets(data)
    knowledge, listings, dialogues = data
    settings = Settings(
        app_env="test",
        provider_mode="mock",
        storage_mode="memory",
        search_mode="memory",
        session_mode="memory",
        data_dir="data",
    )
    services = await create_services(settings)
    index = services.index
    assert isinstance(index, MemoryIndex)
    reranker = LexicalReranker()
    sections = services.knowledge.sections
    inventory = {item.id: item for item in synthetic_listings()}
    modes = ("dense", "hybrid", "hybrid+rerank")
    results: dict[str, dict[str, list[tuple[float, float, float]]]] = {
        kind: {mode: [] for mode in modes} for kind in ("knowledge", "listings")
    }
    for kind, rows in (("knowledge", knowledge), ("listings", listings)):
        for row in rows[:4] if smoke else rows:
            gold_ids = set(row["gold_sources"] if kind == "knowledge" else row["gold_ids"])
            if not gold_ids:
                continue
            query = str(row["query"])
            dense = await index.search(kind, query, limit=5, dense_only=True)
            hybrid = await index.search(kind, query, limit=10)
            texts = [
                (sections[key].text if kind == "knowledge" else inventory[key].description)
                for key in hybrid
            ]
            order = await reranker.rank(query, texts)
            if kind == "knowledge":
                order.sort(
                    key=lambda i: sections[hybrid[i]].title.casefold() in query.casefold(),
                    reverse=True,
                )
            for mode, ranked in zip(
                modes, (dense, hybrid, [hybrid[i] for i in order]), strict=True
            ):
                results[kind][mode].append(ranking_metrics(ranked, gold_ids))

    field_counts = [0, 0, 0]
    fields = ("area", "type", "bedrooms", "transaction", "max_budget")
    for row in listings[:4] if smoke else listings:
        actual = extract_criteria(row["query"]).model_dump()
        gold_criteria = row["criteria"]
        for field in fields:
            if actual[field] == gold_criteria[field]:
                field_counts[0] += 1
            else:
                field_counts[1] += int(actual[field] is not None)
                field_counts[2] += int(gold_criteria[field] is not None)
    tp, fp, fn = field_counts
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0

    advisor = Advisor(services, settings)
    refusal_correct = 0
    faithfulness = 0
    correctness = 0
    qa_count = 0
    for row in knowledge[:4] if smoke else knowledge:
        reply = await advisor.respond(Message(text=row["query"]))
        if not row["gold_sources"]:
            refusal_correct += int(reply.handoff)
        else:
            qa_count += 1
            gold_section = sections[row["gold_sources"][0]]
            faithfulness += int(
                any(
                    (identifier := source.split(" · ")[0]) in sections
                    and sections[identifier].text in reply.text
                    for source in reply.sources
                )
            )
            correctness += int(gold_section.id in " ".join(reply.sources))
    dialogue_correct = 0
    latencies = []
    retrieval_times = []
    speech_times = []
    for row in dialogues[:2] if smoke else dialogues:
        session = None
        for turn in row["turns"]:
            start = perf_counter()
            reply = await advisor.respond(Message(session_id=session, text=turn))
            session = reply.session_id
            state = await advisor._session(session)
            retrieval_times.append(state.call.metrics[-1].retrieval_ms)
            speech_start = perf_counter()
            async for _ in MockTTS().audio(reply.text):
                break
            speech_times.append(elapsed_ms(speech_start))
            latencies.append(elapsed_ms(start))
        assert session
        state = await advisor._session(session)
        dialogue_correct += int(state.call.tools == row["expected_tools"])
        await advisor.end(session)

    lines = [
        "# Evaluation report",
        "",
        "Measured locally with mock providers and memory storage.",
        "Retrieval uses deterministic hash embeddings and a lexical reranker. "
        "Latency measures the simulated text turn and first mock audio frame.",
        f"Datasets contain {len(knowledge)} knowledge questions, {len(listings)} listing queries "
        f"and {len(dialogues)} dialogue scripts.",
        "",
        "| Dataset | Method | Recall@5 | MRR@5 | nDCG@5 |",
        "|---|---|---:|---:|---:|",
    ]
    for kind in results:
        for mode in modes:
            values = results[kind][mode]
            means = [statistics.mean(v[i] for v in values) if values else 0 for i in range(3)]
            lines.append(f"| {kind} | {mode} | {means[0]:.3f} | {means[1]:.3f} | {means[2]:.3f} |")
    unanswerable = sum(not row["gold_sources"] for row in (knowledge[:4] if smoke else knowledge))
    count = min(2, len(dialogues)) if smoke else len(dialogues)
    lines.extend(
        [
            "",
            f"- Extraction field F1 {f1:.3f}",
            f"- Mock judge grounded source rate {faithfulness / max(1, qa_count):.3f}",
            f"- Mock judge source correctness {correctness / max(1, qa_count):.3f}",
            f"- Unanswerable refusal accuracy {refusal_correct / max(1, unanswerable):.3f}",
            f"- Dialogue tool sequence accuracy {dialogue_correct / count:.3f}",
            f"- Simulated latency p50 {percentile(latencies, 0.5):.2f} ms, "
            f"p95 {percentile(latencies, 0.95):.2f} ms",
            f"- Retrieval p50 {percentile(retrieval_times, 0.5):.2f} ms, "
            f"p95 {percentile(retrieval_times, 0.95):.2f} ms",
            f"- Mock TTS first frame p50 {percentile(speech_times, 0.5):.2f} ms, "
            f"p95 {percentile(speech_times, 0.95):.2f} ms",
            "- Live STT and LLM latency were not measured.",
            "",
        ]
    )
    return "\n".join(lines)
