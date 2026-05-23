"""
normalization.py — Deterministic ticket normalization.

Reads tickets.json → produces NormalizedTicket objects.
text_for_model and char_count are computed purely in Python (no LLM).
"""
import json
from pathlib import Path
from typing import List

from app.models import RawTicket, NormalizedTicket
from app.utils import get_logger, load_json, save_json

logger = get_logger("normalization")


def _build_text_for_model(ticket: RawTicket) -> str:
    """Deterministic text representation sent to the LLM."""
    return f"Subject: {ticket.subject}\nMessage: {ticket.message}"


def normalize_tickets(tickets_path: str | Path) -> List[NormalizedTicket]:
    """
    Load raw tickets from disk and return deterministically normalized tickets.
    Does NOT call any external service.
    """
    logger.info(f"Loading raw tickets from: {tickets_path}")
    raw_data = load_json(tickets_path)

    normalized: List[NormalizedTicket] = []
    for item in raw_data:
        raw = RawTicket(**item)
        text = _build_text_for_model(raw)
        nt = NormalizedTicket(
            ticket_id=raw.ticket_id,
            subject=raw.subject,
            message=raw.message,
            channel=raw.channel,
            created_at=raw.created_at,
            text_for_model=text,
            char_count=len(text),
        )
        normalized.append(nt)
        logger.debug(f"  Normalized {nt.ticket_id}: char_count={nt.char_count}")

    logger.info(f"Normalized {len(normalized)} tickets.")
    return normalized


def save_normalized_tickets(
    normalized: List[NormalizedTicket], output_path: str | Path
) -> None:
    data = [nt.model_dump() for nt in normalized]
    save_json(data, output_path)
    logger.info(f"Saved normalized tickets → {output_path}")
