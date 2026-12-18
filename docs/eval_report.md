# Evaluation report

Measured locally with mock providers and memory storage.
Retrieval uses deterministic hash embeddings and a lexical reranker. Latency measures the simulated text turn and first mock audio frame.
Datasets contain 100 knowledge questions, 80 listing queries and 30 dialogue scripts.

| Dataset | Method | Recall@5 | MRR@5 | nDCG@5 |
|---|---|---:|---:|---:|
| knowledge | dense | 1.000 | 0.912 | 0.934 |
| knowledge | hybrid | 1.000 | 0.983 | 0.988 |
| knowledge | hybrid+rerank | 1.000 | 1.000 | 1.000 |
| listings | dense | 0.576 | 0.452 | 0.456 |
| listings | hybrid | 0.755 | 0.564 | 0.592 |
| listings | hybrid+rerank | 0.839 | 0.640 | 0.675 |

- Extraction field F1 1.000
- Mock judge grounded source rate 1.000
- Mock judge source correctness 1.000
- Unanswerable refusal accuracy 1.000
- Dialogue tool sequence accuracy 1.000
- Simulated latency p50 1.21 ms, p95 17.18 ms
- Retrieval p50 0.00 ms, p95 15.20 ms
- Mock TTS first frame p50 0.18 ms, p95 0.62 ms
- Live STT and LLM latency were not measured.
