"""Streamlit user interface for the offline Skyline product preview."""

from __future__ import annotations

import re
from dataclasses import dataclass

import streamlit as st


@dataclass(frozen=True)
class DemoListing:
    """Clearly synthetic listing used only to make the UI preview interactive."""

    reference: str
    title: str
    area: str
    transaction: str
    bedrooms: int
    price_aed: int
    period: str
    description: str
    features: tuple[str, ...]


DEMO_LISTINGS = (
    DemoListing(
        "DEMO-101",
        "Marina view apartment",
        "Dubai Marina",
        "Rent",
        2,
        145_000,
        "year",
        "Bright apartment near the marina promenade and public transport.",
        ("Sea view", "Balcony", "Pool", "Metro nearby"),
    ),
    DemoListing(
        "DEMO-102",
        "JVC garden residence",
        "JVC",
        "Rent",
        2,
        108_000,
        "year",
        "Quiet mid-rise home close to neighborhood parks and everyday shops.",
        ("Community garden", "Pool", "Parking", "Pet friendly"),
    ),
    DemoListing(
        "DEMO-103",
        "Downtown skyline suite",
        "Downtown Dubai",
        "Rent",
        1,
        125_000,
        "year",
        "Furnished apartment with city views a short drive from the boulevard.",
        ("Furnished", "Gym", "Concierge"),
    ),
    DemoListing(
        "DEMO-104",
        "Business Bay canal home",
        "Business Bay",
        "Rent",
        2,
        139_000,
        "year",
        "Modern apartment overlooking the canal, with shops in the building.",
        ("Canal view", "Gym", "Pool", "Parking"),
    ),
    DemoListing(
        "DEMO-105",
        "Dubai Hills family villa",
        "Dubai Hills",
        "Buy",
        3,
        3_250_000,
        "total",
        "Family-sized villa near parks and community facilities.",
        ("Garden", "Community pool", "Parking", "Near park"),
    ),
    DemoListing(
        "DEMO-106",
        "JLT furnished apartment",
        "JLT",
        "Rent",
        1,
        92_000,
        "year",
        "Furnished home near restaurants, lakeside paths, and metro stations.",
        ("Furnished", "Metro nearby", "Lake view"),
    ),
    DemoListing(
        "DEMO-107",
        "Palm Jumeirah residence",
        "Palm Jumeirah",
        "Buy",
        2,
        4_100_000,
        "total",
        "Illustrative two-bedroom residence with a waterfront outlook.",
        ("Sea view", "Beach access", "Pool", "Gym"),
    ),
    DemoListing(
        "DEMO-108",
        "Arabian Ranches townhouse",
        "Arabian Ranches",
        "Buy",
        3,
        2_650_000,
        "total",
        "Townhouse-style family home near community green spaces.",
        ("Garden", "Community pool", "Parking", "Pet friendly"),
    ),
)

AREA_ALIASES = {
    "dubai marina": ("dubai marina", "marina"),
    "jvc": ("jvc", "jumeirah village circle"),
    "downtown dubai": ("downtown", "downtown dubai"),
    "business bay": ("business bay",),
    "dubai hills": ("dubai hills", "hills estate"),
    "jlt": ("jlt", "jumeirah lakes towers"),
    "palm jumeirah": ("palm jumeirah", "the palm"),
    "arabian ranches": ("arabian ranches", "the ranches"),
}


def _format_aed(amount: int) -> str:
    return f"AED {amount:,.0f}"


def _listing_matches(
    listing: DemoListing,
    area: str,
    transaction: str,
    bedrooms: int,
    budget: int,
) -> bool:
    return (
        (area == "All areas" or listing.area == area)
        and (transaction == "Any" or listing.transaction == transaction)
        and (bedrooms == 0 or listing.bedrooms == bedrooms)
        and (budget <= 0 or listing.price_aed <= budget)
    )


def _parse_demo_request(message: str) -> tuple[str | None, str, int | None, int | None]:
    """Extract a few obvious search fields for the explicitly mocked chat preview."""
    normalized = message.casefold()
    area: str | None = None
    for canonical, aliases in AREA_ALIASES.items():
        if any(alias in normalized for alias in aliases):
            area = canonical
            break

    bed_match = re.search(r"\b(one|two|three|four|1|2|3|4)\s*[- ]?bed(?:room)?s?\b", normalized)
    bed_words = {"one": 1, "two": 2, "three": 3, "four": 4}
    bedrooms = None
    if bed_match:
        token = bed_match.group(1)
        bedrooms = bed_words.get(token, int(token) if token.isdigit() else None)

    transaction = "Buy" if re.search(r"\b(buy|buying|sale|purchase)\b", normalized) else "Rent"
    budget_pattern = (
        r"\b(?:under|below|up to|max(?:imum)?|budget(?: of)?)\s+"
        r"aed?\s*([\d,.]+)\s*(k|m|thousand|million)?"
    )
    budget_match = re.search(budget_pattern, normalized)
    budget = None
    if budget_match:
        number = float(budget_match.group(1).replace(",", ""))
        scale = (budget_match.group(2) or "").lower()
        if scale in {"k", "thousand"}:
            number *= 1_000
        elif scale in {"m", "million"}:
            number *= 1_000_000
        budget = int(number)
    return area, transaction, bedrooms, budget


def _render_listing(listing: DemoListing) -> None:
    with st.container(border=True):
        st.subheader(listing.title)
        st.caption(
            f"{listing.area} · {listing.bedrooms} bedroom · Synthetic sample {listing.reference}"
        )
        st.markdown(f"### {_format_aed(listing.price_aed)} / {listing.period}")
        st.write(listing.description)
        st.write(" · ".join(listing.features))


def _render_search() -> None:
    st.subheader("Find a sample property")
    st.caption(
        "Filters run locally against eight illustrative records; they are not live inventory."
    )
    with st.form("listing-search"):
        first, second = st.columns(2)
        areas = sorted({item.area for item in DEMO_LISTINGS})
        area = first.selectbox("Area", ["All areas", *areas])
        transaction = second.selectbox("Looking to", ["Any", "Rent", "Buy"])
        third, fourth = st.columns(2)
        bedrooms = third.selectbox(
            "Bedrooms", [0, 1, 2, 3, 4], format_func=lambda n: "Any" if n == 0 else str(n)
        )
        budget = fourth.number_input("Maximum budget in AED (0 = any)", min_value=0, step=25_000)
        submitted = st.form_submit_button("Search sample homes", type="primary")

    if submitted:
        matches = [
            listing
            for listing in DEMO_LISTINGS
            if _listing_matches(listing, area, transaction, bedrooms, int(budget))
        ]
        st.session_state["search_matches"] = [item.reference for item in matches]

    shown_refs = st.session_state.get("search_matches")
    if shown_refs is not None:
        matches = [item for item in DEMO_LISTINGS if item.reference in shown_refs]
        if not matches:
            st.info("No sample records match those filters. Try changing one of them.")
        for listing in matches:
            _render_listing(listing)


def _render_advisor_preview() -> None:
    st.subheader("Try a text request")
    st.info(
        "Preview only: this chat uses simple local matching over synthetic sample homes. "
        "It is not connected to an AI model, real listings, voice calls, or the knowledge base."
    )
    if "preview_messages" not in st.session_state:
        st.session_state.preview_messages = []

    for message in st.session_state.preview_messages:
        with st.chat_message(message["role"]):
            st.write(message["content"])
            if message.get("references"):
                for listing in DEMO_LISTINGS:
                    if listing.reference in message["references"]:
                        _render_listing(listing)

    prompt = st.chat_input("Try: 2-bedroom apartment in Dubai Marina under 150k a year")
    if prompt:
        st.session_state.preview_messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.write(prompt)

        if re.search(r"\b(ejari|commission|dld|fee|mortgage|visa|legal)\b", prompt, re.I):
            reply = (
                "The verified Dubai property knowledge sources are not connected yet, "
                "so I can’t give a grounded answer to that."
            )
            references: list[str] = []
        else:
            area, transaction, bedrooms, budget = _parse_demo_request(prompt)
            matches = [
                listing
                for listing in DEMO_LISTINGS
                if (area is None or listing.area.casefold() == area.casefold())
                and listing.transaction == transaction
                and (bedrooms is None or listing.bedrooms == bedrooms)
                and (budget is None or listing.price_aed <= budget)
            ][:3]
            if matches:
                reply = (
                    f"I found {len(matches)} matching synthetic sample home(s) for this preview."
                )
                references = [item.reference for item in matches]
            else:
                reply = (
                    "I couldn’t find a match in the small synthetic preview set. "
                    "Try the filter search or change an area, bedroom count, or budget."
                )
                references = []

        st.session_state.preview_messages.append(
            {"role": "assistant", "content": reply, "references": references}
        )
        with st.chat_message("assistant"):
            st.write(reply)
            for listing in DEMO_LISTINGS:
                if listing.reference in references:
                    _render_listing(listing)


def main() -> None:
    st.set_page_config(page_title="Skyline Properties Dubai", page_icon="🏙️", layout="wide")
    st.title("Skyline Properties Dubai")
    st.caption("Property advisor preview · Local demo mode")

    with st.sidebar:
        st.header("Skyline")
        st.write("Dubai property advisor")
        st.divider()
        st.success("Web interface is running")
        st.warning("Listings, voice calls, and verified property guidance are not connected yet.")

    overview, search, advisor = st.tabs(["Overview", "Property search", "Advisor preview"])
    with overview:
        first, second, third = st.columns(3)
        first.metric("Voice calls", "Not connected")
        second.metric("Live listings", "Not connected")
        third.metric("Knowledge sources", "Not connected")
        st.markdown("### What you can try here")
        st.write(
            "Explore a small set of synthetic homes, filter them by area and budget, "
            "or try the rule-based text preview. This page is a UI demonstration; "
            "it does not contact an agent or make bookings."
        )

    with search:
        _render_search()

    with advisor:
        _render_advisor_preview()


if __name__ == "__main__":
    main()
