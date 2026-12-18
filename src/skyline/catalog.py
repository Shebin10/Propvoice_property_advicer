"""Reproducible synthetic inventory and spoken criteria normalization."""

import os
import random
import re
from datetime import date, timedelta
from pathlib import Path

from skyline.domain import Criteria, Listing, PropertyType, Transaction

ROOT = Path(os.environ.get("SKYLINE_ROOT", ".")).resolve()
AREAS = {
    "Dubai Marina": ("dubai marina", "marina"),
    "JVC": ("jvc", "jumeirah village circle"),
    "Downtown Dubai": ("downtown dubai", "downtown"),
    "Business Bay": ("business bay",),
    "Palm Jumeirah": ("palm jumeirah", "the palm"),
    "JLT": ("jlt", "jumeirah lakes towers"),
    "Dubai Hills": ("dubai hills", "hills estate"),
    "Arabian Ranches": ("arabian ranches", "the ranches"),
    "Dubai Creek Harbour": ("dubai creek harbour", "creek harbor", "creek harbour"),
    "Mirdif": ("mirdif",),
}
AMENITIES = ("pool", "gym", "parking", "balcony", "garden", "metro nearby", "sea view")
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
NUMBER_WORDS = {
    "zero": 0,
    **WORDS,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}


def spoken_amount(words: list[str]) -> int:
    total = current = 0
    decimal = ""
    after_point = False
    for word in words:
        if word == "and":
            continue
        if word == "point":
            after_point = True
        elif word in NUMBER_WORDS:
            if after_point:
                decimal += str(NUMBER_WORDS[word])
            else:
                current += NUMBER_WORDS[word]
        elif word == "hundred":
            current *= 100
        elif word in {"thousand", "million"}:
            scale = 1000 if word == "thousand" else 1_000_000
            if decimal:
                current = int(float(f"{current}.{decimal}") * scale)
                decimal = ""
                total += current
            else:
                total += current * scale
            current = 0
    return total + current


def synthetic_listings() -> list[Listing]:
    """Generate stable fictional inventory for the portfolio and offline demo."""
    rng = random.Random(42)
    rows: list[Listing] = []
    types: tuple[PropertyType, ...] = ("apartment", "villa", "townhouse", "studio")
    transactions: tuple[Transaction, ...] = ("rent", "buy")
    for i in range(300):
        area = list(AREAS)[i % len(AREAS)]
        kind = rng.choices(types, weights=(65, 12, 12, 11))[0]
        if area == "Arabian Ranches":
            kind = rng.choice(("villa", "townhouse"))
        beds = 0 if kind == "studio" else rng.randint(1 if kind == "apartment" else 3, 5)
        transaction = rng.choice(transactions)
        size = rng.randint(420, 650) if beds == 0 else beds * rng.randint(520, 760)
        base = (65_000 + beds * 32_000) if transaction == "rent" else (750_000 + beds * 720_000)
        if area in {"Palm Jumeirah", "Downtown Dubai", "Dubai Marina"}:
            base = int(base * 1.25)
        price = round(base * rng.uniform(0.8, 1.25) / 1000) * 1000
        if i in {0, 1}:
            kind, beds, transaction = "apartment", 2, "rent"
            size = 1350
            price = 145_000 if i == 0 else 108_000
        amenities = sorted(rng.sample(AMENITIES, k=rng.randint(2, 5)))
        furnished = rng.choice((True, False))
        view = rng.choice(("city", "garden", "water", "community"))
        title = f"{area} {kind} {i + 1}"
        description = (
            f"Illustrative {kind} in {area} with {beds} bedrooms and a {view} outlook. "
            f"{'Furnished' if furnished else 'Unfurnished'} home with {', '.join(amenities)}. "
            f"{'Quiet family setting' if beds >= 3 else 'Convenient urban location'}."
        )
        rows.append(
            Listing(
                id=f"SKY-{i + 1:04d}",
                title=title,
                area=area,
                type=kind,
                bedrooms=beds,
                bathrooms=max(1, beds),
                size_sqft=size,
                price_aed=price,
                transaction=transaction,
                furnished=furnished,
                view=view,
                floor=0 if kind in {"villa", "townhouse"} else rng.randint(1, 45),
                amenities=amenities,
                parking=1 if "parking" in amenities else 0,
                pets_allowed=rng.choice((True, False)),
                available_from=date(2026, 1, 1) + timedelta(days=rng.randint(0, 700)),
                description=description,
            )
        )
    return rows


def extract_criteria(text: str, previous: Criteria | None = None) -> Criteria:
    """Normalize common spoken area names, bedroom counts and AED budgets."""
    value = text.casefold().replace("-", " ")
    updates: dict[str, object] = {}
    for area, aliases in AREAS.items():
        if any(re.search(r"\b" + re.escape(alias) + r"\b", value) for alias in aliases):
            updates["area"] = area
            break
    for kind in ("apartment", "villa", "townhouse", "studio"):
        if re.search(r"\b" + kind + r"s?\b", value):
            updates["type"] = kind
            break
    bed = re.search(r"\b(\d+|one|two|three|four|five)\s*(?:bed(?:room)?s?|br)\b", value)
    if bed:
        token = bed.group(1)
        updates["bedrooms"] = int(token) if token.isdigit() else WORDS[token]
    if "studio" in value:
        updates["bedrooms"] = 0
    if re.search(r"\b(rent|rental|lease|yearly|per year)\b", value):
        updates["transaction"] = "rent"
    if re.search(r"\b(buy|buying|purchase|sale)\b", value):
        updates["transaction"] = "buy"
    budget = re.search(
        r"\b(?:under|below|up to|max(?:imum)?|budget(?: of)?)\s+(?:aed\s*)?"
        r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|million|m)?\b",
        value,
    )
    if budget:
        raw, scale = budget.groups()
        amount = float(raw.replace(",", ""))
        multiplier = {"k": 1000, "thousand": 1000, "m": 1000000, "million": 1000000}
        updates["max_budget"] = int(amount * multiplier.get(scale or "", 1))
    else:
        spoken = re.search(
            r"\b(?:under|below|up to|max(?:imum)?|budget(?: of)?)\s+"
            r"((?:(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
            r"twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
            r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|"
            r"thousand|million|point|and)\s*)+)",
            value,
        )
        if spoken:
            updates["max_budget"] = spoken_amount(spoken.group(1).split())
    if "unfurnished" in value:
        updates["furnished"] = False
    elif "furnished" in value:
        updates["furnished"] = True
    amenities = [a for a in AMENITIES if a in value]
    if amenities:
        updates["amenities"] = amenities
    if any(term in value for term in ("quiet", "family", "near the metro", "sea view")):
        updates["preferences"] = text
    base = previous or Criteria()
    return Criteria.model_validate({**base.model_dump(), **updates})


def matches(listing: Listing, criteria: Criteria) -> bool:
    return (
        (criteria.area is None or listing.area == criteria.area)
        and (criteria.type is None or listing.type == criteria.type)
        and (criteria.bedrooms is None or listing.bedrooms == criteria.bedrooms)
        and (criteria.transaction is None or listing.transaction == criteria.transaction)
        and (criteria.furnished is None or listing.furnished == criteria.furnished)
        and (criteria.min_budget is None or listing.price_aed >= criteria.min_budget)
        and (criteria.max_budget is None or listing.price_aed <= criteria.max_budget)
        and all(a.casefold() in listing.amenities for a in criteria.amenities)
        and (criteria.move_in is None or listing.available_from <= criteria.move_in)
    )


def write_listings() -> None:
    path = ROOT / "data" / "listings" / "listings.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(row.model_dump_json() for row in synthetic_listings()) + "\n", encoding="utf-8"
    )
