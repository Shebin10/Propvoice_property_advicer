# Decisions

## Phase 0

- Use `uv` with exact direct and development dependency versions to make installs repeatable.
- Keep provider contracts small and asynchronous. Live integrations will be added behind these contracts in later phases; CI uses deterministic offline fakes.
- Use JSON structured logging. Caller data should be masked before it is attached to log fields in later call-path code.
- The compose stack includes PostgreSQL, Redis, and Qdrant from the beginning so local infrastructure has a stable shape. Application persistence and provider connections are added in their respective phases.
- Synthetic portfolio data and operational examples will be labeled as illustrative and not legal advice.
- Keep FastAPI on port 8000 and run the Streamlit console on port 8501.

## Application and retrieval

- Connect the console to the FastAPI endpoints for property search, conversations, viewing requests and operations.
- Use deterministic synthetic listings and local mock providers for the default setup. Memory data disappears on restart.
- Use PostgreSQL for records, Redis for conversation state and Qdrant for hybrid retrieval when running Compose. Database migrations run during API bootstrap.
- Keep document sections and citations with retrieved guidance. The guides are illustrative and require review against current official requirements.
- Measure retrieval against generated evaluation sets. Offline results describe the synthetic dataset and cannot establish live provider quality.

## Integration limits

- The local media simulator exercises speech events, playback and interruption. Public phone ingress remains disabled. Human transfer records a request without connecting a call.
- Live provider adapters have not been verified with real accounts. PostgreSQL, Redis and a running Qdrant server also require integration testing in the Compose environment.
- Production deployment requires additional work and independent review. This build is not production ready.
