# Architecture

~~~mermaid
flowchart LR
  UI[Streamlit console] --> API[FastAPI]
  API --> Advisor[Advisor and tools]
  Advisor --> Listings[Listing search]
  Advisor --> Knowledge[Knowledge retrieval]
  Listings --> Store[PostgreSQL or memory]
  Listings --> Index[Qdrant or memory index]
  Knowledge --> Index
  Advisor --> Sessions[Redis or memory sessions]
  Advisor --> Providers[Model and SMS providers]
  Simulator[Local media simulator] --> Advisor
  Simulator --> Speech[Speech adapters]
~~~

The API owns conversation state and tools. Search filters the structured
inventory before ranking matching descriptions. Knowledge retrieval returns
section identifiers and sources. The console calls the API for every search
and conversation.

## Simulated call turn

~~~mermaid
sequenceDiagram
  participant C as Simulator
  participant V as Media pipeline
  participant A as Advisor
  participant R as Retrieval
  C->>V: Start and caller text or media
  V->>A: Final transcript
  A->>R: Search or knowledge tool
  R-->>A: Matches or source sections
  A-->>V: Response text
  V-->>C: Audio frames and mark
  C->>V: New speech
  V-->>C: Clear playback
~~~

The simulator accepts Twilio shaped messages and an additional text event for
offline use. The public live phone entry point is disabled in this version.
