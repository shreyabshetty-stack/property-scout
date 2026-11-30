"""Phase 1 verification tests: dataset constraints, PII scrubbing, and RAG guide chunks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.clean_listings import (
    MAX_LISTINGS,
    MAX_NEIGHBORHOODS,
    assert_no_pii,
    is_currently_available,
)

ROOT = Path(__file__).resolve().parent.parent
CLEANED_PATH = ROOT / "data" / "listings_cleaned.json"
GUIDES_PATH = ROOT / "data" / "neighborhood_guides" / "guides_chunks.json"

REQUIRED_LISTING_FIELDS = {
    "listing_id",
    "source_pin_id",
    "source_url",
    "availability_status",
    "neighborhood",
    "sub_locality",
    "latitude",
    "longitude",
    "rent_inr",
    "deposit_inr",
    "bedrooms_bhk",
    "sqft",
    "furnishing",
    "society_name",
    "amenities",
    "pet_friendly",
    "scraped_at",
    "pii_verified_clean",
}

REQUIRED_GUIDE_FIELDS = {
    "chunk_id",
    "neighborhood",
    "topic",
    "source_title",
    "source_url",
    "section_heading",
    "retrieved_at",
    "text",
}


def test_not_for_rent_excluded() -> None:
    """Transparency-only pins marked 'Not for rent' or missing listing_type must be excluded."""
    assert not is_currently_available({"pin_kind": "rent", "listing_type": None, "rent_amount": 25000})
    assert not is_currently_available(
        {"pin_kind": "rent", "listing_type": "whole_flat", "rent_amount": 25000, "feedback": "Not for rent, reference only"}
    )
    assert not is_currently_available({"pin_kind": "tolet_spot", "listing_type": "whole_flat", "rent_amount": 25000})
    assert is_currently_available({"pin_kind": "rent", "listing_type": "whole_flat", "rent_amount": 32000})


def test_pii_assertion_catches_leaks() -> None:
    """PII scrubber must reject phone numbers, emails, flat numbers, and forbidden keys."""
    with pytest.raises(ValueError):
        assert_no_pii({"listing_id": "x", "society_name": "Call 9876543210"})
    with pytest.raises(ValueError):
        assert_no_pii({"listing_id": "x", "society_name": "owner@example.com"})
    with pytest.raises(ValueError):
        assert_no_pii({"listing_id": "x", "society_name": "Flat No 402, Oakwood"})
    with pytest.raises(ValueError):
        assert_no_pii({"listing_id": "x", "owner_name": "Ramesh"})


def test_cleaned_listings_constraints() -> None:
    """Cleaned dataset must satisfy volume, neighborhood, availability, schema, and PII rules."""
    listings = json.loads(CLEANED_PATH.read_text(encoding="utf-8"))
    assert 1 <= len(listings) <= MAX_LISTINGS
    neighborhoods = {item["neighborhood"] for item in listings}
    assert 1 <= len(neighborhoods) <= MAX_NEIGHBORHOODS

    for item in listings:
        assert REQUIRED_LISTING_FIELDS.issubset(item.keys())
        assert item["availability_status"] == "available"
        assert item["pii_verified_clean"] is True
        assert item["rent_inr"] > 0
        assert_no_pii(item)


def test_neighborhood_guides_cover_all_listing_areas() -> None:
    """Guide chunks must cover every neighborhood in listings_cleaned.json with valid citations."""
    listings = json.loads(CLEANED_PATH.read_text(encoding="utf-8"))
    listing_areas = {item["neighborhood"] for item in listings}

    chunks = json.loads(GUIDES_PATH.read_text(encoding="utf-8"))
    assert len(chunks) > 0
    chunk_areas = {c["neighborhood"] for c in chunks}
    assert listing_areas.issubset(chunk_areas)

    seen_ids: set[str] = set()
    for chunk in chunks:
        assert REQUIRED_GUIDE_FIELDS.issubset(chunk.keys())
        assert chunk["chunk_id"] not in seen_ids
        seen_ids.add(chunk["chunk_id"])
        assert chunk["source_url"].startswith("https://")
        assert len(chunk["text"].strip()) > 20
