"""
run_pipeline.py — Entry point for the full triage pipeline.

Usage:
    python run_pipeline.py

Runs all stages sequentially:
    INIT → INPUTS_LOADED → TICKETS_NORMALIZED → TRIAGE_PREDICTED
    → HUMAN_REVIEW_COMPLETE → FINAL_QUEUE_GENERATED
    → VALIDATION_COMPLETE → RESULTS_FINALISED
"""
import sys
from pathlib import Path

# Load .env before anything else
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from app.utils import print_stage, get_logger
from app.pipeline import (
    stage_inputs_loaded,
    stage_normalize,
    stage_triage,
    stage_human_review,
    stage_final_queue,
    stage_inline_validation,
)

logger = get_logger("run_pipeline")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

BASE = Path(__file__).parent
TICKETS_PATH      = BASE / "tickets.json"
CONFIG_PATH       = BASE / "triage_config.json"
OUTPUTS_DIR       = BASE / "outputs"
LOGS_DIR          = BASE / "logs"

NORMALIZED_PATH   = OUTPUTS_DIR / "normalized_tickets.json"
PREDICTIONS_PATH  = OUTPUTS_DIR / "triage_predictions.json"
OVERRIDES_PATH    = OUTPUTS_DIR / "review_overrides.json"
FINAL_QUEUE_PATH  = OUTPUTS_DIR / "final_queue.json"
SUMMARY_PATH      = OUTPUTS_DIR / "queue_summary.md"
ESCALATIONS_PATH  = OUTPUTS_DIR / "escalations.json"
LLM_LOG_PATH      = LOGS_DIR   / "llm_calls.jsonl"

OUTPUTS_DIR.mkdir(exist_ok=True)
LOGS_DIR.mkdir(exist_ok=True)


def main() -> int:
    # -----------------------------------------------------------------------
    # INIT
    # -----------------------------------------------------------------------
    print_stage("INIT")
    logger.info("Support Triage Pipeline starting...")

    try:
        # -----------------------------------------------------------------------
        # INPUTS_LOADED
        # -----------------------------------------------------------------------
        raw_tickets, config = stage_inputs_loaded(TICKETS_PATH, CONFIG_PATH)

        # -----------------------------------------------------------------------
        # TICKETS_NORMALIZED
        # -----------------------------------------------------------------------
        normalized = stage_normalize(TICKETS_PATH, NORMALIZED_PATH)

        # -----------------------------------------------------------------------
        # TRIAGE_PREDICTED
        # -----------------------------------------------------------------------
        predictions = stage_triage(
            normalized, config, PREDICTIONS_PATH, LLM_LOG_PATH
        )

        # -----------------------------------------------------------------------
        # HUMAN_REVIEW_COMPLETE
        # -----------------------------------------------------------------------
        overrides = stage_human_review(predictions, config, OVERRIDES_PATH)

        # -----------------------------------------------------------------------
        # FINAL_QUEUE_GENERATED
        # -----------------------------------------------------------------------
        final_items = stage_final_queue(
            predictions, overrides, config,
            FINAL_QUEUE_PATH, SUMMARY_PATH, ESCALATIONS_PATH,
        )

        # -----------------------------------------------------------------------
        # VALIDATION_COMPLETE
        # -----------------------------------------------------------------------
        valid = stage_inline_validation(normalized, predictions, final_items, config)
        if not valid:
            logger.warning(
                "Validation found issues — run 'python validate.py' for details."
            )

        # -----------------------------------------------------------------------
        # RESULTS_FINALISED
        # -----------------------------------------------------------------------
        print_stage("RESULTS_FINALISED")
        logger.info("Pipeline complete. Artifacts generated:")
        artifacts = [
            NORMALIZED_PATH, PREDICTIONS_PATH, OVERRIDES_PATH,
            FINAL_QUEUE_PATH, SUMMARY_PATH, ESCALATIONS_PATH, LLM_LOG_PATH,
        ]
        for a in artifacts:
            exists = "✓" if a.exists() else "✗ MISSING"
            logger.info(f"  {exists}  {a.relative_to(BASE)}")

        return 0

    except KeyboardInterrupt:
        logger.info("Pipeline interrupted by user.")
        return 1
    except Exception as exc:
        logger.exception(f"Pipeline failed: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
