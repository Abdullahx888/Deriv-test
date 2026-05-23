"""
validation.py — Deterministic validation helpers used inline by the pipeline.

Also re-exported for use by validate.py (the standalone script).
"""
from typing import List, Dict, Any

from app.models import NormalizedTicket, TriagePrediction, ReviewOverride
from app.utils import get_logger

logger = get_logger("validation")


# ---------------------------------------------------------------------------
# Allowed value sets
# ---------------------------------------------------------------------------

def validate_category(category: str, allowed: List[str]) -> bool:
    return category in allowed


def validate_priority(priority: str, allowed: List[str]) -> bool:
    return priority in allowed


def validate_route_to(category: str, routing_rules: Dict[str, str], route_to: str) -> bool:
    expected = routing_rules.get(category)
    return expected is not None and route_to == expected


def validate_reply_word_limit(reply: str, limit: int) -> bool:
    return len(reply.split()) <= limit


# ---------------------------------------------------------------------------
# Prediction validation + fallback
# ---------------------------------------------------------------------------

FALLBACK = {
    "category": "other",
    "priority": "normal",
    "route_to": "manual_review_queue",
}


def validate_and_fix_prediction(
    raw: Dict[str, Any],
    allowed_categories: List[str],
    allowed_priorities: List[str],
    routing_rules: Dict[str, str],
    reply_word_limit: int,
    ticket_id: str,
) -> TriagePrediction:
    """
    Validate a single raw LLM output dict.
    Apply fallback for invalid or missing fields.
    Compute route_to deterministically from routing_rules in Python.
    """
    ticket_id_out = raw.get("ticket_id", ticket_id)

    # --- category ---
    category = raw.get("category", "").strip().lower()
    if category not in allowed_categories:
        logger.warning(
            f"{ticket_id}: invalid category '{category}' → fallback 'other'"
        )
        category = FALLBACK["category"]

    # --- priority ---
    priority = raw.get("priority", "").strip().lower()
    if priority not in allowed_priorities:
        logger.warning(
            f"{ticket_id}: invalid priority '{priority}' → fallback 'normal'"
        )
        priority = FALLBACK["priority"]

    # --- route_to (always computed in Python, never from LLM) ---
    route_to = routing_rules.get(category, FALLBACK["route_to"])

    # --- reason ---
    reason = str(raw.get("reason", "No reason provided.")).strip()

    # --- suggested_reply: enforce word limit ---
    suggested_reply = str(raw.get("suggested_reply", "")).strip()
    words = suggested_reply.split()
    if len(words) > reply_word_limit:
        logger.warning(
            f"{ticket_id}: reply exceeds {reply_word_limit} words "
            f"({len(words)}) → truncating"
        )
        suggested_reply = " ".join(words[:reply_word_limit])

    # --- confidence ---
    try:
        confidence = float(raw.get("confidence", 0.5))
        confidence = max(0.0, min(1.0, confidence))
    except (TypeError, ValueError):
        logger.warning(f"{ticket_id}: invalid confidence → defaulting 0.5")
        confidence = 0.5

    return TriagePrediction(
        ticket_id=ticket_id_out,
        category=category,
        priority=priority,
        reason=reason,
        suggested_reply=suggested_reply,
        confidence=confidence,
        route_to=route_to,
    )


# ---------------------------------------------------------------------------
# Override validation
# ---------------------------------------------------------------------------

def validate_override(
    ticket_id: str,
    category: str,
    priority: str,
    allowed_categories: List[str],
    allowed_priorities: List[str],
    known_ticket_ids: List[str],
) -> tuple[bool, str]:
    """Returns (is_valid, error_message)."""
    if ticket_id not in known_ticket_ids:
        return False, f"Unknown ticket_id: {ticket_id}"
    if category not in allowed_categories:
        return False, f"Invalid category '{category}' for {ticket_id}"
    if priority not in allowed_priorities:
        return False, f"Invalid priority '{priority}' for {ticket_id}"
    return True, ""
