"""Streamlit console for the Skyline API."""

import base64
from typing import Any

import httpx
import streamlit as st

from skyline.catalog import AREAS
from skyline.core.config import get_settings


def api(method: str, path: str, **kwargs: Any) -> Any:
    """Call the application API from the interactive UI."""
    try:
        response = httpx.request(
            method, get_settings().api_url.rstrip("/") + path, timeout=30, **kwargs
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text
        try:
            body = exc.response.json()
            if isinstance(body, dict) and "detail" in body:
                detail = str(body["detail"])
        except ValueError:
            pass
        st.error(detail or f"The API returned {exc.response.status_code}.")
        return None
    except (httpx.HTTPError, ValueError) as exc:
        st.error(f"Could not reach the Skyline API. Start it on port 8000. ({type(exc).__name__})")
        return None


def listing_card(item: dict[str, Any]) -> None:
    with st.container(border=True):
        st.subheader(item["title"])
        period = " / year" if item["transaction"] == "rent" else ""
        st.markdown(f"**AED {item['price_aed']:,}{period}**")
        furnished = "furnished" if item["furnished"] else "unfurnished"
        st.caption(
            f"{item['id']} · {item['area']} · {item['bedrooms']} bedrooms · "
            f"{item['bathrooms']} bathrooms · {item['size_sqft']:,} sqft · "
            f"{item['type']} · {furnished}"
        )
        amenities = ", ".join(item.get("amenities") or []) or "None listed"
        st.write(f"{item['view']} view · floor {item['floor']} · {amenities}")
        st.write(item["description"])


def search_page() -> None:
    st.subheader("Property search")
    with st.form("search"):
        left, right = st.columns(2)
        area = left.selectbox("Area", ["Any", *AREAS])
        transaction = right.selectbox("Rent or buy", ["Any", "rent", "buy"])
        beds = left.selectbox("Bedrooms", ["Any", 0, 1, 2, 3, 4, 5])
        kind = right.selectbox("Type", ["Any", "apartment", "villa", "townhouse", "studio"])
        budget = left.number_input("Maximum budget in AED", min_value=0, step=25000)
        furnished = right.selectbox("Furnishing", ["Any", "furnished", "unfurnished"])
        preferences = st.text_input("Preferences", placeholder="Quiet, near the metro")
        submitted = st.form_submit_button("Search", type="primary")
    if submitted:
        result = api(
            "POST",
            "/api/listings/search",
            json={
                "area": None if area == "Any" else area,
                "transaction": None if transaction == "Any" else transaction,
                "bedrooms": None if beds == "Any" else beds,
                "type": None if kind == "Any" else kind,
                "furnished": None if furnished == "Any" else furnished == "furnished",
                "max_budget": int(budget) if budget else None,
                "preferences": preferences,
            },
        )
        if result is not None:
            st.session_state["results"] = result
    result = st.session_state.get("results")
    if result:
        if result["relaxed"]:
            st.info(f"Search relaxed {result['relaxed']}.")
        if not result["listings"]:
            st.info("No matching properties. Try changing a filter.")
        for item in result["listings"]:
            listing_card(item)


def advisor_page() -> None:
    st.subheader("Advisor")
    st.caption("Ask about a home or a Dubai property topic. Listings are synthetic.")
    messages = st.session_state.setdefault("messages", [])
    for message in messages:
        with st.chat_message(message["role"]):
            st.write(message["text"])
    prompt = st.chat_input("Try: 2-bedroom apartment in Dubai Marina under 150k a year")
    if prompt:
        messages.append({"role": "user", "text": prompt})
        result = api(
            "POST",
            "/api/advisor",
            json={"text": prompt, "session_id": st.session_state.get("session_id")},
        )
        if result:
            st.session_state["session_id"] = result["session_id"]
            messages.append({"role": "assistant", "text": result["text"]})
            st.rerun()
    if st.button("End conversation"):
        session_id = st.session_state.get("session_id")
        if session_id:
            api("POST", f"/api/advisor/{session_id}/end")
        st.session_state.pop("session_id", None)
        st.session_state["messages"] = []
        st.rerun()


def playback_button(text: str) -> None:
    """Let the browser read the advisor response aloud."""
    encoded = base64.b64encode(text.encode()).decode("ascii")
    html(
        f"""<button id="play" style="padding:8px 14px;cursor:pointer">Play response aloud</button>
        <script>
        document.getElementById('play').onclick = () => {{
          const bytes = Uint8Array.from(atob('{encoded}'), c => c.charCodeAt(0));
          const text = new TextDecoder().decode(bytes);
          window.speechSynthesis.cancel();
          window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
        }};
        </script>""",
        height=45,
    )


def voice_page(provider_mode: str) -> None:
    st.subheader("Voice demo")
    st.caption(
        "Type a message, or record one. Recordings go to Deepgram. This tab does not dial a phone."
    )
    if not st.session_state.get("voice_active", False):
        if st.button("Start voice session"):
            st.session_state["voice_active"] = True
            st.session_state["voice_messages"] = []
            st.session_state.pop("voice_session", None)
            st.session_state.pop("voice_summary", None)
            st.session_state["voice_draft"] = ""
            st.rerun()
        if summary := st.session_state.get("voice_summary"):
            st.success("Session ended.")
            st.write(summary)
        return

    if provider_mode == "live":
        recording = st.audio_input("Record a message")
        if recording and st.button("Transcribe recording"):
            result = api("POST", "/api/voice/transcribe", content=recording.getvalue())
            if result is not None:
                st.session_state["voice_draft"] = result["text"]
    else:
        st.info("Mock mode uses typed messages. Recording transcription requires live speech.")

    messages = st.session_state.setdefault("voice_messages", [])
    for message in messages:
        with st.chat_message(message["role"]):
            st.write(message["text"])
    if messages and messages[-1]["role"] == "assistant":
        playback_button(messages[-1]["text"])
        st.caption("Playback uses your browser's available speech voices.")

    with st.form("voice_message_form", clear_on_submit=True):
        message = st.text_input("Caller message", key="voice_draft")
        send = st.form_submit_button("Send message")
    if send and message.strip():
        result = api(
            "POST",
            "/api/advisor",
            json={"text": message, "session_id": st.session_state.get("voice_session")},
        )
        if result:
            st.session_state["voice_session"] = result["session_id"]
            messages.extend(
                [{"role": "user", "text": message}, {"role": "assistant", "text": result["text"]}]
            )
            st.rerun()
    if st.button("End voice session"):
        session = st.session_state.get("voice_session")
        if session and api("POST", f"/api/advisor/{session}/end") is None:
            return
        if session:
            calls = api("GET", "/api/calls") or []
            record = next((call for call in calls if call["id"] == session), None)
            st.session_state["voice_summary"] = record["summary"] if record else "Session ended."
        st.session_state["voice_active"] = False
        st.rerun()


def viewing_page() -> None:
    st.subheader("Viewing requests")
    with st.form("viewing"):
        listing_id = st.text_input("Listing reference", placeholder="SKY-0001")
        day = st.date_input("Date")
        hour = st.selectbox("Time", ["10:00", "12:00", "15:00", "17:00"])
        name = st.text_input("Name")
        phone = st.text_input("Phone number", placeholder="+971...")
        consent = st.checkbox("I agree to save these contact details")
        confirmed = st.checkbox("I confirm the listing, date, time, name and phone")
        submitted = st.form_submit_button("Book viewing")
    if submitted:
        result = api(
            "POST",
            "/api/tools",
            json={
                "name": "book_viewing",
                "arguments": {
                    "listing_id": listing_id,
                    "at": f"{day.isoformat()}T{hour}:00+04:00",
                    "name": name,
                    "phone": phone,
                    "consent": consent,
                    "confirmed": confirmed,
                },
            },
        )
        if isinstance(result, dict) and "id" in result:
            st.success(f"Viewing booked. Reference {result['id']}")
        elif result:
            st.info(result)
    rows = api("GET", "/api/viewings")
    if rows:
        st.dataframe(rows, use_container_width=True)
        with st.form("change-viewing"):
            identifier = st.text_input("Viewing reference")
            action = st.selectbox("Action", ["cancel_viewing", "reschedule_viewing"])
            new_day = st.date_input("New date")
            new_hour = st.selectbox("New time", ["10:00", "12:00", "15:00", "17:00"])
            confirm = st.checkbox("Confirm this change")
            change = st.form_submit_button("Apply change")
        if change:
            result = api(
                "POST",
                "/api/tools",
                json={
                    "name": action,
                    "arguments": {
                        "viewing_id": identifier,
                        "confirmed": confirm,
                        "at": f"{new_day.isoformat()}T{new_hour}:00+04:00",
                    },
                },
            )
            st.write(result)


def main() -> None:
    st.set_page_config(page_title="Skyline Properties Dubai", page_icon="🏙️", layout="wide")
    st.title("Skyline Properties Dubai")
    status = api("GET", "/api/status")
    if status is None:
        st.code(
            "uv run uvicorn skyline.main:app --host 127.0.0.1 --port 8000 --app-dir src",
            language="powershell",
        )
        st.stop()
    st.caption(
        f"Provider mode {status['providers']} · Storage {status['storage']} · "
        f"Search {status['search']} · Synthetic inventory"
    )
    overview, search, advisor, voice, viewings, operations = st.tabs(
        ["Overview", "Property search", "Advisor", "Voice demo", "Viewings", "Operations"]
    )
    with overview:
        st.write("Search properties, chat with the advisor, and manage viewing requests.")
        calls = api("GET", "/api/calls") or []
        leads = api("GET", "/api/leads") or []
        bookings = api("GET", "/api/viewings") or []
        one, two, three = st.columns(3)
        one.metric("Conversations", len(calls))
        two.metric("Leads", len(leads))
        three.metric("Viewings", len(bookings))
    with search:
        search_page()
    with advisor:
        advisor_page()
    with voice:
        voice_page(status["providers"])
    with viewings:
        viewing_page()
    with operations:
        st.subheader("Conversation records")
        calls = api("GET", "/api/calls") or []
        intents = ["All", *sorted({call["intent"] for call in calls})]
        intent = st.selectbox("Filter by intent", intents)
        if intent != "All":
            calls = [call for call in calls if call["intent"] == intent]
        if calls:
            daily: dict[str, int] = {}
            for call in calls:
                day = call["started_at"][:10]
                daily[day] = daily.get(day, 0) + 1
            st.bar_chart(
                {"Date": list(daily), "Conversations": list(daily.values())},
                x="Date",
                y="Conversations",
            )
            for call in calls:
                with st.expander(f"{call['started_at']} · {call['intent']} · {call['id']}"):
                    st.write(call["summary"])
                    st.json(call["transcript"])
                    st.write("Sources", call["sources"])
                    st.write("Metrics", call["metrics"])
                    st.write("Lead score", call["lead_score"], call["lead_score_reason"])
        else:
            st.info("Conversations appear here after using the advisor.")
        st.subheader("Leads")
        st.write(api("GET", "/api/leads") or [])


if __name__ == "__main__":
    main()
