"""Async n8n webhook client for shortlist PDF compilation and email delivery."""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from backend.models import Citation, SessionState

logger = logging.getLogger("property_scout.n8n")


def build_n8n_payload(
    state: SessionState,
    recipient_email: str,
    citations: list[Citation],
) -> dict[str, Any]:
    """Build a PII-free shortlist + booking payload (aside from ephemeral recipient_email)."""
    shortlist_items = []
    for item in state.shortlist:
        metro = item.osm_snapshot.nearest_metro
        metro_str = f"{metro.name} ({metro.distance_m}m, ~{metro.walk_min} min)" if metro else "Unavailable"
        shortlist_items.append(
            {
                "listing_id": item.listing_id,
                "society_name": item.listing.society_name,
                "neighborhood": item.listing.neighborhood,
                "rent_inr": item.listing.rent_inr,
                "bedrooms_bhk": item.listing.bedrooms_bhk,
                "amenities": item.listing.amenities,
                "nearest_metro": metro_str,
                "citations": item.rag_citations,
            }
        )

    return {
        "session_id": state.session_id,
        "recipient_email": recipient_email,
        "preferences": state.preferences.model_dump(),
        "shortlist": shortlist_items,
        "citations": [c.model_dump() for c in citations],
        "booking": state.booking.model_dump(),
    }


async def send_shortlist_email(
    state: SessionState,
    recipient_email: str,
    citations: list[Citation],
) -> bool:
    """Invoke n8n webhook asynchronously with shared-secret auth; never log recipient_email."""
    webhook_url = os.getenv("N8N_WEBHOOK_URL", "").strip()
    if not webhook_url:
        logger.info("N8N_WEBHOOK_URL not set; skipping email dispatch for session_id=%s", state.session_id)
        return False

    secret = os.getenv("N8N_WEBHOOK_SECRET", "")
    payload = build_n8n_payload(state, recipient_email, citations)
    headers = {"X-Webhook-Secret": secret} if secret else {}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(webhook_url, json=payload, headers=headers)
        logger.info("n8n webhook session_id=%s status=%s", state.session_id, resp.status_code)
        return 200 <= resp.status_code < 300
    except Exception as exc:
        logger.warning("n8n webhook failed session_id=%s err=%s", state.session_id, type(exc).__name__)
        return False
