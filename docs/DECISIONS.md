# Decisions

## Phase 0

- Use `uv` with exact direct and development dependency versions to make installs repeatable.
- Keep provider contracts small and asynchronous. Live integrations will be added behind these contracts in later phases; CI uses deterministic offline fakes.
- Use JSON structured logging. Caller data should be masked before it is attached to log fields in later call-path code.
- The compose stack includes PostgreSQL, Redis, and Qdrant from the beginning so local infrastructure has a stable shape. Application persistence and provider connections are added in their respective phases.
- Synthetic portfolio data and operational examples will be labeled as illustrative and not legal advice.
