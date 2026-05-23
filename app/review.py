"""
review.py — Human review / override stage.

Displays predictions in terminal, prompts for overrides,
validates strictly, and returns override records.
"""
from typing import List, Dict

from app.models import TriagePrediction, ReviewOverride
from app.validation import validate_override
from app.utils import get_logger, save_json

logger = get_logger("review")


def display_predictions(predictions: List[TriagePrediction]) -> None:
    """Print predictions to terminal in a readable format."""
    border = "-" * 60
    print(f"\n{border}")
    print("  TRIAGE PREDICTIONS SUMMARY")
    print(f"{border}")
    for p in predictions:
        print(
            f"\n  [{p.ticket_id}]"
            f"\n    Category  : {p.category}"
            f"\n    Priority  : {p.priority}"
            f"\n    Confidence: {p.confidence:.2f}"
            f"\n    Route To  : {p.route_to}"
            f"\n    Reason    : {p.reason}"
            f"\n    Reply     : {p.suggested_reply[:80]}{'...' if len(p.suggested_reply) > 80 else ''}"
        )
    print(f"\n{border}\n")


def collect_overrides(
    predictions: List[TriagePrediction],
    allowed_categories: List[str],
    allowed_priorities: List[str],
) -> List[ReviewOverride]:
    """
    Prompt reviewer for overrides via stdin.
    Validates each override strictly before accepting.
    Returns list of ReviewOverride objects.
    """
    known_ids = [p.ticket_id for p in predictions]

    print("Enter any overrides as: ticket_id,category,priority")
    print("Press Enter on an empty line when done.\n")

    overrides: List[ReviewOverride] = []
    seen_ids: set = set()

    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not line:
            break

        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3:
            print(f"  ✗ Invalid format. Expected: ticket_id,category,priority")
            continue

        ticket_id, category, priority = parts
        category = category.lower()
        priority = priority.lower()

        ok, err = validate_override(
            ticket_id, category, priority,
            allowed_categories, allowed_priorities, known_ids
        )
        if not ok:
            print(f"  ✗ {err}")
            continue

        if ticket_id in seen_ids:
            print(f"  ✗ Duplicate override for {ticket_id} — ignoring.")
            continue

        seen_ids.add(ticket_id)
        overrides.append(ReviewOverride(
            ticket_id=ticket_id,
            category=category,
            priority=priority,
        ))
        print(f"  ✓ Override accepted: {ticket_id} → {category} / {priority}")

    logger.info(f"Collected {len(overrides)} override(s).")
    return overrides


def save_overrides(overrides: List[ReviewOverride], output_path: str) -> None:
    data = [o.model_dump() for o in overrides]
    save_json(data, output_path)
    logger.info(f"Saved review overrides → {output_path}")
