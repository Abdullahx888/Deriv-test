"""
pipeline.py — Core pipeline orchestrator.

Runs all stages sequentially, tracking state.
Generates all output artifacts.
"""
import json
from pathlib import Path
from typing import List, Dict
from datetime import datetime, timezone

from app.models import (
    NormalizedTicket, TriagePrediction, ReviewOverride,
    FinalQueueItem, EscalationItem,
)
from app.normalization import normalize_tickets, save_normalized_tickets
from app.llm import call_llm_batch
from app.review import display_predictions, collect_overrides, save_overrides
from app.utils import get_logger, load_json, save_json, print_stage

logger = get_logger("pipeline")


# ---------------------------------------------------------------------------
# Stage 1 – INPUTS_LOADED
# ---------------------------------------------------------------------------

def stage_inputs_loaded(tickets_path: Path, config_path: Path) -> tuple[list, dict]:
    print_stage("INPUTS_LOADED")
    raw_tickets = load_json(tickets_path)
    config = load_json(config_path)
    logger.info(f"Loaded {len(raw_tickets)} raw tickets from {tickets_path}")
    logger.info(f"Config loaded from {config_path}")
    return raw_tickets, config


# ---------------------------------------------------------------------------
# Stage 2 – TICKETS_NORMALIZED
# ---------------------------------------------------------------------------

def stage_normalize(
    tickets_path: Path, normalized_path: Path
) -> List[NormalizedTicket]:
    print_stage("TICKETS_NORMALIZED")
    normalized = normalize_tickets(tickets_path)
    save_normalized_tickets(normalized, normalized_path)
    return normalized


# ---------------------------------------------------------------------------
# Stage 3 – TRIAGE_PREDICTED
# ---------------------------------------------------------------------------

def stage_triage(
    normalized: List[NormalizedTicket],
    config: dict,
    predictions_path: Path,
    llm_log_path: Path,
) -> List[TriagePrediction]:
    print_stage("TRIAGE_PREDICTED")
    predictions = call_llm_batch(normalized, config, str(llm_log_path))
    data = [p.model_dump() for p in predictions]
    save_json(data, predictions_path)
    logger.info(f"Saved triage predictions → {predictions_path}")
    return predictions


# ---------------------------------------------------------------------------
# Stage 4 – HUMAN_REVIEW_COMPLETE
# ---------------------------------------------------------------------------

def stage_human_review(
    predictions: List[TriagePrediction],
    config: dict,
    overrides_path: Path,
) -> List[ReviewOverride]:
    print_stage("HUMAN_REVIEW_COMPLETE")
    display_predictions(predictions)
    overrides = collect_overrides(
        predictions,
        config["allowed_categories"],
        config["allowed_priorities"],
    )
    save_overrides(overrides, str(overrides_path))
    return overrides


# ---------------------------------------------------------------------------
# Stage 5 – FINAL_QUEUE_GENERATED
# ---------------------------------------------------------------------------

def stage_final_queue(
    predictions: List[TriagePrediction],
    overrides: List[ReviewOverride],
    config: dict,
    final_queue_path: Path,
    summary_path: Path,
    escalations_path: Path,
) -> List[FinalQueueItem]:
    print_stage("FINAL_QUEUE_GENERATED")

    routing_rules = config["routing_rules"]
    threshold = config["escalation_confidence_threshold"]

    override_map: Dict[str, ReviewOverride] = {o.ticket_id: o for o in overrides}
    final_items: List[FinalQueueItem] = []
    escalations: List[EscalationItem] = []

    for pred in predictions:
        override = override_map.get(pred.ticket_id)
        was_overridden = override is not None

        if was_overridden:
            final_category = override.category
            final_priority = override.priority
            final_route_to = routing_rules.get(final_category, "manual_review_queue")
        else:
            final_category = pred.category
            final_priority = pred.priority
            final_route_to = pred.route_to or routing_rules.get(
                final_category, "manual_review_queue"
            )

        item = FinalQueueItem(
            ticket_id=pred.ticket_id,
            final_category=final_category,
            final_priority=final_priority,
            final_route_to=final_route_to,
            suggested_reply=pred.suggested_reply,
            was_overridden=was_overridden,
        )
        final_items.append(item)

        # --- Escalation check (deterministic Python logic) ---
        escalate = (final_category == "other") or (pred.confidence < threshold)
        if escalate:
            esc_reason_parts = []
            if final_category == "other":
                esc_reason_parts.append("category is 'other'")
            if pred.confidence < threshold:
                esc_reason_parts.append(
                    f"confidence {pred.confidence:.2f} < {threshold}"
                )
            escalations.append(EscalationItem(
                ticket_id=pred.ticket_id,
                reason="; ".join(esc_reason_parts),
                category=final_category,
                priority=final_priority,
                confidence=pred.confidence,
            ))

    # Save final queue
    save_json([i.model_dump() for i in final_items], final_queue_path)
    logger.info(f"Saved final queue → {final_queue_path}")

    # Save escalations
    save_json([e.model_dump() for e in escalations], escalations_path)
    logger.info(f"Saved escalations → {escalations_path}")

    # Generate markdown summary
    _generate_summary(final_items, escalations, summary_path)

    return final_items


def _generate_summary(
    items: List[FinalQueueItem],
    escalations: List[EscalationItem],
    path: Path,
) -> None:
    from collections import Counter

    categories = Counter(i.final_category for i in items)
    priorities = Counter(i.final_priority for i in items)
    queues = Counter(i.final_route_to for i in items)
    overridden = [i for i in items if i.was_overridden]

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [
        f"# Support Triage Queue Summary",
        f"",
        f"_Generated: {ts}_",
        f"",
        f"## Overview",
        f"",
        f"| Metric | Count |",
        f"|--------|-------|",
        f"| Total Tickets | {len(items)} |",
        f"| Overridden | {len(overridden)} |",
        f"| Escalated | {len(escalations)} |",
        f"",
        f"## Counts by Category",
        f"",
        f"| Category | Count |",
        f"|----------|-------|",
    ]
    for cat, count in sorted(categories.items()):
        lines.append(f"| {cat} | {count} |")

    lines += [
        f"",
        f"## Counts by Priority",
        f"",
        f"| Priority | Count |",
        f"|----------|-------|",
    ]
    for pri, count in sorted(priorities.items()):
        lines.append(f"| {pri} | {count} |")

    lines += [
        f"",
        f"## Queue Breakdown",
        f"",
        f"| Queue | Count |",
        f"|-------|-------|",
    ]
    for q, count in sorted(queues.items()):
        lines.append(f"| {q} | {count} |")

    lines += [
        f"",
        f"## Overridden Tickets",
        f"",
    ]
    if overridden:
        for i in overridden:
            lines.append(
                f"- **{i.ticket_id}**: "
                f"{i.final_category} / {i.final_priority} → `{i.final_route_to}`"
            )
    else:
        lines.append("_No tickets were overridden._")

    lines += [
        f"",
        f"## Escalated Tickets",
        f"",
    ]
    if escalations:
        for e in escalations:
            lines.append(
                f"- **{e.ticket_id}**: {e.reason} "
                f"(confidence: {e.confidence:.2f})"
            )
    else:
        lines.append("_No tickets were escalated._")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    logger.info(f"Saved queue summary → {path}")


# ---------------------------------------------------------------------------
# Stage 6 – VALIDATION_COMPLETE  (inline sanity check)
# ---------------------------------------------------------------------------

def stage_inline_validation(
    normalized: List[NormalizedTicket],
    predictions: List[TriagePrediction],
    final_items: List[FinalQueueItem],
    config: dict,
) -> bool:
    print_stage("VALIDATION_COMPLETE")
    issues: List[str] = []

    ticket_ids = {n.ticket_id for n in normalized}
    pred_ids = {p.ticket_id for p in predictions}

    # One prediction per ticket
    if ticket_ids != pred_ids:
        issues.append(
            f"Ticket ID mismatch: input={ticket_ids}, predictions={pred_ids}"
        )

    allowed_categories = config["allowed_categories"]
    allowed_priorities = config["allowed_priorities"]
    routing_rules = config["routing_rules"]
    reply_word_limit = config["reply_word_limit"]

    for p in predictions:
        if p.category not in allowed_categories:
            issues.append(f"{p.ticket_id}: invalid category '{p.category}'")
        if p.priority not in allowed_priorities:
            issues.append(f"{p.ticket_id}: invalid priority '{p.priority}'")
        if len(p.suggested_reply.split()) > reply_word_limit:
            issues.append(f"{p.ticket_id}: reply exceeds word limit")

    for item in final_items:
        expected_route = routing_rules.get(item.final_category)
        if item.final_route_to != expected_route:
            issues.append(
                f"{item.ticket_id}: route_to '{item.final_route_to}' "
                f"!= expected '{expected_route}'"
            )

    if issues:
        for iss in issues:
            logger.error(f"Validation issue: {iss}")
        return False

    logger.info("Inline validation passed — all checks OK.")
    return True
