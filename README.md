# Skyline Properties Dubai

Skyline is a fictional Dubai property agency. This project includes a FastAPI
advisor, a Streamlit console, synthetic inventory, document retrieval and a
local Media Streams simulator.

## Run locally

Open PowerShell in the project directory. The app uses live providers and
PostgreSQL, Redis, and Qdrant, so start the databases before the app.

~~~powershell
cd C:\Users\ASUS\OneDrive\Desktop\PropVoice
uv sync --all-groups
docker compose up -d postgres redis qdrant
uv run python -m skyline.launch
~~~

Then open [http://127.0.0.1:8501](http://127.0.0.1:8501). Keep PowerShell open.
Press Ctrl+C to stop the API and console. The databases keep running until
`docker compose stop`. The API is at
[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).
The first start migrates the database, loads the 300 listings, and builds the
search index with OpenAI embeddings. Listings, chats, and viewings stay in
PostgreSQL. Advisor replies use OpenAI. Browser recordings use Deepgram.
Sending a shortlist uses Twilio SMS. Those calls spend provider credit.

If you need separate terminals, start the API with
`uv run uvicorn skyline.main:app --host 127.0.0.1 --port 8000` and the
console with `uv run streamlit run src/skyline/dashboard.py --server.port 8501`.

## Run with Docker

Install and start Docker Desktop, copy `.env.example` to `.env` if you do
not already have one, then run `docker compose up --build`. Open port 8501
for the console. Compose starts PostgreSQL, Redis and Qdrant and initializes
the database and search collections. Use `docker compose down` to stop them.
The named volumes retain database and vector data.

## Try the console

Search for a two bedroom rental in Dubai Marina. In Advisor, ask for a
two bedroom apartment in JVC for rent, then ask about the second option.
Request a viewing and follow the prompts. The Viewings tab can also book,
reschedule or cancel a request. Operations shows conversations and leads.
All inventory is synthetic. The agency is fictional.

## Voice demo

Open **Voice demo**, select **Start voice session**, and type a caller message.
Select **Play response aloud** to hear the reply using your browser's speech
voices. End the session to see its summary in the console and Operations.

In live provider mode with an OpenAI API key, the tab also offers a microphone
recorder. Selecting **Transcribe recording** sends the recording to OpenAI.
Review the text before sending it to the advisor. Provider usage may incur costs.
Mock mode does not transcribe microphone recordings. The browser demo does not
place or receive Twilio calls.

## Configuration

The application reads environment variables and the local `.env` file.
`PROVIDER_MODE=mock` uses deterministic responses and simulated SMS.
`STORAGE_MODE=postgres`, `SEARCH_MODE=qdrant` and `SESSION_MODE=redis`
select the Compose services. `API_URL` tells the console where to reach the API.
Database URLs and provider keys are listed in `.env.example`.

Live text, embedding, speech and SMS adapters run when `PROVIDER_MODE=live`
and the matching keys are set. `POST /voice/incoming` returns Twilio stream
instructions for `wss://PUBLIC_HOST/ws/media`. A real inbound call needs
`PUBLIC_HOST` to be a public hostname that reaches this API, plus
`TWILIO_PHONE_NUMBER`. The console voice tab still types or records in the
browser. It does not dial out. Human transfer records the request and does
not place a second call. `ANTHROPIC_API_KEY` and `ELEVENLABS_API_KEY` are
unused.

## Data and evaluation

~~~powershell
uv run python -m skyline.cli seed
uv run python -m skyline.cli ingest
uv run python -m skyline.cli eval
uv run pytest
uv run ruff check src tests migrations
uv run mypy src
~~~

For PostgreSQL, run migrations with `uv run alembic upgrade head` before
seeding. The evaluation writes [docs/eval_report.md](docs/eval_report.md)
and datasets in `eval/`. Results use mock providers and local memory.
See [architecture](docs/architecture.md), [decisions](docs/DECISIONS.md)
and the [demo script](docs/DEMO_SCRIPT.md).

## Limitations

The property guides are illustrative and do not constitute legal advice.
Consult Dubai Land Department or a qualified adviser for current requirements.
Reranking stays lexical unless `COHERE_API_KEY` is set. A public phone
hostname and a filled `TWILIO_PHONE_NUMBER` are still required before Twilio
can deliver a live call to this machine.
