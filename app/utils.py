"""
utils.py — Shared utility helpers.
"""
import json
import logging
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

def get_logger(name: str) -> logging.Logger:
    """Return a consistently-formatted logger."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        fmt = logging.Formatter(
            "[%(asctime)s] %(levelname)-8s %(name)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
        handler.setFormatter(fmt)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


# ---------------------------------------------------------------------------
# JSON I/O
# ---------------------------------------------------------------------------

def load_json(path: str | Path) -> dict | list:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def save_json(data: dict | list, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)


def append_jsonl(record: dict, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# Stage printer
# ---------------------------------------------------------------------------

STAGES = [
    "INIT",
    "INPUTS_LOADED",
    "TICKETS_NORMALIZED",
    "TRIAGE_PREDICTED",
    "HUMAN_REVIEW_COMPLETE",
    "FINAL_QUEUE_GENERATED",
    "VALIDATION_COMPLETE",
    "RESULTS_FINALISED",
]

_stage_logger = get_logger("stage")


def print_stage(stage: str) -> None:
    border = "=" * 60
    _stage_logger.info(border)
    _stage_logger.info(f"  STAGE: {stage}")
    _stage_logger.info(border)
