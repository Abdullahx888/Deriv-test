"""
validate.py — Standalone post-run validation script.

Usage:
    python validate.py

Checks all generated artifacts for correctness and consistency.
Exits 0 on success, 1 on failure.
"""
import sys
import json
from pathlib import Path

# Load .env
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from app.utils import get_logger, load_json

logger = get_logger("validate")

BASE = Path(__file__).parent
OUTPUTS_DIR = BASE / "outputs"
LOGS_DIR    = BASE / "logs"

REQUIRED_ARTIFACTS = {
    "normalized_tickets.json": OUTPUTS_DIR / "normalized_tickets.json",
    "triage_predictions.json": OUTPUTS_DIR / "triage_predictions.json",
    "review_overrides.json":   OUTPUTS_DIR / "review_overrides.json",
    "final_queue.json":        OUTPUTS_DIR / "final_queue.json",
    "queue_summary.md":        OUTPUTS_DIR / "queue_summary.md",
    "escalations.json":        OUTPUTS_DIR / "escalations.json",
    "llm_calls.jsonl":         LOGS_DIR    / "llm_calls.jsonl",
}

ERRORS: list[str] = []
WARNINGS: list[str] = []


def err(msg: str) -> None:
    ERRORS.append(msg)
    logger.error(f"  FAIL: {msg}")


def warn(msg: str) -> None:
    WARNINGS.append(msg)
    logger.warning(f"  WARN: {msg}")


def ok(msg: str) -> None:
    logger.info(f"  OK:   {msg}")


# ---------------------------------------------------------------------------
# Check 1: Required artifacts exist and are valid JSON
# ---------------------------------------------------------------------------

def check_artifacts_exist() -> dict:
    """Returns dict of loaded artifact data for downstream checks."""
    data = {}
    for name, path in REQUIRED_ARTIFACTS.items():
        if not path.exists():
            err(f"Missing artifact: {path}")
            continue
        ok(f"Exists: {name}")

        if path.suffix == ".json":
            try:
                data[name] = load_json(path)
                ok(f"Valid JSON: {name}")
            except json.JSONDecodeError as e:
                err(f"Invalid JSON in {name}: {e}")
        elif path.suffix == ".jsonl":
            try:
                records = []
                with open(path, encoding="utf-8") as fh:
                    for i, line in enumerate(fh, 1):
                        line = line.strip()
                        if line:
                            records.append(json.loads(line))
                data[name] = records
                ok(f"Valid JSONL: {name} ({len(records)} records)")
            except json.JSONDecodeError as e:
                err(f"Invalid JSONL in {name}: {e}")
        elif path.suffix == ".md":
            content = path.read_text(encoding="utf-8")
            if len(content.strip()) > 0:
                ok(f"Non-empty: {name}")
            else:
                err(f"Empty file: {name}")
            data[name] = content
    return data


# ---------------------------------------------------------------------------
# Check 2: Normalization happened before LLM call
# ---------------------------------------------------------------------------

def check_normalization_before_llm(data: dict) -> None:
    normalized = data.get("normalized_tickets.json")
    llm_logs = data.get("llm_calls.jsonl", [])

    if not normalized:
        err("Cannot verify normalization order — normalized_tickets.json missing.")
        return

    for ticket in normalized:
        for field in ("ticket_id", "subject", "message", "channel",
                      "created_at", "text_for_model", "char_count"):
            if field not in ticket:
                err(f"Normalized ticket missing field: {field}")
                return

    ok("Normalization fields present.")

    # Verify char_count is deterministic
    for t in normalized:
        expected_char_count = len(t["text_for_model"])
        if t["char_count"] != expected_char_count:
            err(
                f"{t['ticket_id']}: char_count {t['char_count']} "
                f"!= len(text_for_model) {expected_char_count}"
            )
        else:
            ok(f"{t['ticket_id']}: char_count verified ({t['char_count']})")

    # Verify text_for_model format
    for t in normalized:
        text = t["text_for_model"]
        if not text.startswith("Subject:"):
            err(f"{t['ticket_id']}: text_for_model does not start with 'Subject:'")
        elif "\nMessage:" not in text:
            err(f"{t['ticket_id']}: text_for_model missing 'Message:' section")
        else:
            ok(f"{t['ticket_id']}: text_for_model format OK")

    # LLM log should reference normalized_tickets.json as input
    llm_inputs_ok = all(
        "normalized_tickets.json" in str(r.get("input_artifacts", []))
        for r in llm_logs
    )
    if llm_logs and not llm_inputs_ok:
        warn("LLM log does not reference normalized_tickets.json as input.")
    elif llm_logs:
        ok("LLM log references normalized_tickets.json.")


# ---------------------------------------------------------------------------
# Check 3: One prediction per ticket
# ---------------------------------------------------------------------------

def check_one_prediction_per_ticket(data: dict) -> None:
    normalized = data.get("normalized_tickets.json", [])
    predictions = data.get("triage_predictions.json", [])

    if not normalized or not predictions:
        return

    normalized_ids = {t["ticket_id"] for t in normalized}
    predicted_ids = {p["ticket_id"] for p in predictions}

    missing = normalized_ids - predicted_ids
    extra = predicted_ids - normalized_ids
    dupes = len(predictions) - len(predicted_ids)

    if missing:
        err(f"Tickets without predictions: {missing}")
    else:
        ok(f"All {len(normalized_ids)} tickets have a prediction.")

    if extra:
        err(f"Predictions for unknown tickets: {extra}")

    if dupes > 0:
        err(f"{dupes} duplicate predictions detected.")
    else:
        ok("No duplicate predictions.")


# ---------------------------------------------------------------------------
# Check 4: Allowed category/priority values
# ---------------------------------------------------------------------------

def check_allowed_values(data: dict, config: dict) -> None:
    predictions = data.get("triage_predictions.json", [])
    allowed_categories = config.get("allowed_categories", [])
    allowed_priorities = config.get("allowed_priorities", [])

    for p in predictions:
        tid = p.get("ticket_id", "?")
        cat = p.get("category", "")
        pri = p.get("priority", "")

        if cat not in allowed_categories:
            err(f"{tid}: invalid category '{cat}'")
        else:
            ok(f"{tid}: category '{cat}' valid")

        if pri not in allowed_priorities:
            err(f"{tid}: invalid priority '{pri}'")
        else:
            ok(f"{tid}: priority '{pri}' valid")


# ---------------------------------------------------------------------------
# Check 5: Correct route_to mappings
# ---------------------------------------------------------------------------

def check_route_mappings(data: dict, config: dict) -> None:
    predictions = data.get("triage_predictions.json", [])
    routing_rules = config.get("routing_rules", {})

    for p in predictions:
        tid = p.get("ticket_id", "?")
        cat = p.get("category", "")
        route = p.get("route_to", "")
        expected = routing_rules.get(cat)

        if expected is None:
            warn(f"{tid}: no routing rule for category '{cat}'")
        elif route != expected:
            err(f"{tid}: route_to '{route}' != expected '{expected}'")
        else:
            ok(f"{tid}: route_to '{route}' correct")


# ---------------------------------------------------------------------------
# Check 6: Override correctness
# ---------------------------------------------------------------------------

def check_overrides(data: dict, config: dict) -> None:
    overrides = data.get("review_overrides.json", [])
    final_queue = data.get("final_queue.json", [])
    allowed_categories = config.get("allowed_categories", [])
    allowed_priorities = config.get("allowed_priorities", [])
    routing_rules = config.get("routing_rules", {})

    final_map = {i["ticket_id"]: i for i in final_queue}

    for o in overrides:
        tid = o.get("ticket_id", "?")
        cat = o.get("category", "")
        pri = o.get("priority", "")

        if cat not in allowed_categories:
            err(f"Override {tid}: invalid category '{cat}'")
        if pri not in allowed_priorities:
            err(f"Override {tid}: invalid priority '{pri}'")

        # Final output should reflect override
        final = final_map.get(tid)
        if final is None:
            err(f"Override {tid}: not present in final_queue.json")
            continue

        if final["final_category"] != cat:
            err(
                f"Override {tid}: final_category '{final['final_category']}' "
                f"!= override '{cat}'"
            )
        else:
            ok(f"Override {tid}: final_category '{cat}' applied correctly")

        if not final.get("was_overridden"):
            err(f"Override {tid}: was_overridden should be True in final_queue")
        else:
            ok(f"Override {tid}: was_overridden=True confirmed")

        expected_route = routing_rules.get(cat)
        if final["final_route_to"] != expected_route:
            err(
                f"Override {tid}: final_route_to '{final['final_route_to']}' "
                f"!= expected '{expected_route}'"
            )
        else:
            ok(f"Override {tid}: final_route_to '{expected_route}' correct")

    if not overrides:
        ok("No overrides to validate.")


# ---------------------------------------------------------------------------
# Check 7: Reply word limits
# ---------------------------------------------------------------------------

def check_reply_word_limits(data: dict, config: dict) -> None:
    predictions = data.get("triage_predictions.json", [])
    limit = config.get("reply_word_limit", 80)

    for p in predictions:
        tid = p.get("ticket_id", "?")
        reply = p.get("suggested_reply", "")
        words = len(reply.split())
        if words > limit:
            err(f"{tid}: reply has {words} words, limit is {limit}")
        else:
            ok(f"{tid}: reply word count {words} ≤ {limit}")


# ---------------------------------------------------------------------------
# Check 8: Final outputs reflect overrides
# ---------------------------------------------------------------------------

def check_final_reflects_overrides(data: dict) -> None:
    overrides = data.get("review_overrides.json", [])
    final_queue = data.get("final_queue.json", [])

    override_ids = {o["ticket_id"] for o in overrides}
    final_map = {i["ticket_id"]: i for i in final_queue}

    for tid in override_ids:
        fi = final_map.get(tid)
        if fi and not fi.get("was_overridden"):
            err(f"{tid}: in overrides but was_overridden=False in final_queue")
        elif fi:
            ok(f"{tid}: was_overridden=True in final_queue")

    # Non-overridden tickets should have was_overridden=False
    for fi in final_queue:
        tid = fi["ticket_id"]
        if tid not in override_ids and fi.get("was_overridden"):
            err(f"{tid}: not overridden but was_overridden=True in final_queue")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    logger.info("=" * 60)
    logger.info("  RUNNING VALIDATION")
    logger.info("=" * 60)

    # Load config for validation rules
    config_path = BASE / "triage_config.json"
    if not config_path.exists():
        logger.error(f"Config file missing: {config_path}")
        return 1
    config = load_json(config_path)

    # 1. Check artifacts exist
    logger.info("\n[1] Checking required artifacts...")
    data = check_artifacts_exist()

    # 2. Normalization correctness
    logger.info("\n[2] Checking normalization...")
    check_normalization_before_llm(data)

    # 3. One prediction per ticket
    logger.info("\n[3] Checking prediction coverage...")
    check_one_prediction_per_ticket(data)

    # 4. Allowed category/priority values
    logger.info("\n[4] Checking allowed values...")
    check_allowed_values(data, config)

    # 5. Route mappings
    logger.info("\n[5] Checking route_to mappings...")
    check_route_mappings(data, config)

    # 6. Override correctness
    logger.info("\n[6] Checking override correctness...")
    check_overrides(data, config)

    # 7. Reply word limits
    logger.info("\n[7] Checking reply word limits...")
    check_reply_word_limits(data, config)

    # 8. Final outputs reflect overrides
    logger.info("\n[8] Checking final outputs reflect overrides...")
    check_final_reflects_overrides(data)

    # -----------------------------------------------------------------------
    # Results
    # -----------------------------------------------------------------------
    logger.info("\n" + "=" * 60)
    if ERRORS:
        logger.error(f"VALIDATION FAILED — {len(ERRORS)} error(s) found:")
        for e in ERRORS:
            logger.error(f"  ✗ {e}")
        if WARNINGS:
            logger.warning(f"{len(WARNINGS)} warning(s):")
            for w in WARNINGS:
                logger.warning(f"  ⚠ {w}")
        return 1
    else:
        logger.info(f"VALIDATION PASSED — all checks OK.")
        if WARNINGS:
            logger.warning(f"{len(WARNINGS)} warning(s):")
            for w in WARNINGS:
                logger.warning(f"  ⚠ {w}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
