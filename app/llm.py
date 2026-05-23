"""
llm.py — Batch LLM call for triage predictions.

Supports two providers, selected via triage_config.json:
  provider = "groq"   → uses Groq client (GROQ_API_KEY)
  provider = "openai" → uses OpenAI client (OPENAI_API_KEY)

All tickets are sent in ONE batch call.
Output is validated and fallback-applied before returning.
LLM call is logged to logs/llm_calls.jsonl.
"""
import hashlib
import json
import os
from datetime import datetime, timezone
from typing import List, Dict, Any

from dotenv import load_dotenv

from app.models import NormalizedTicket, TriagePrediction
from app.validation import validate_and_fix_prediction
from app.utils import get_logger, append_jsonl

load_dotenv()
logger = get_logger("llm")


# ---------------------------------------------------------------------------
# Client factory
# ---------------------------------------------------------------------------

def _get_client(provider: str):
    """Return the appropriate client based on provider string."""
    if provider == "groq":
        from groq import Groq
        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            raise EnvironmentError("GROQ_API_KEY not set in environment.")
        logger.info("Using provider: Groq")
        return Groq(api_key=api_key)
    else:
        from openai import OpenAI
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise EnvironmentError("OPENAI_API_KEY not set in environment.")
        logger.info("Using provider: OpenAI")
        return OpenAI(api_key=api_key)


# ---------------------------------------------------------------------------
# Prompt builders
# ---------------------------------------------------------------------------

def _hash_prompt(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]


def _build_system_prompt(
    allowed_categories: List[str],
    allowed_priorities: List[str],
    reply_word_limit: int,
) -> str:
    categories_str = ", ".join(allowed_categories)
    priorities_str = ", ".join(allowed_priorities)
    return f"""You are a support triage assistant. You will receive a list of support tickets.

For EACH ticket, return a JSON object with these fields:
- ticket_id (string): same as input
- category (string): one of [{categories_str}]
- priority (string): one of [{priorities_str}]
- reason (string): 1-2 sentence explanation of your classification
- suggested_reply (string): a helpful draft reply, max {reply_word_limit} words
- confidence (float): your confidence score between 0.0 and 1.0

Return a JSON array containing one object per ticket.
Do NOT include any text outside the JSON array.
Do NOT invent new categories or priorities."""


def _build_user_prompt(tickets: List[NormalizedTicket]) -> str:
    ticket_list = [
        {"ticket_id": t.ticket_id, "text": t.text_for_model}
        for t in tickets
    ]
    return json.dumps(ticket_list, indent=2)


# ---------------------------------------------------------------------------
# Main batch call
# ---------------------------------------------------------------------------

def call_llm_batch(
    tickets: List[NormalizedTicket],
    config: dict,
    llm_log_path: str,
) -> List[TriagePrediction]:
    """
    Send all tickets to the LLM in a single batch call.
    Returns validated TriagePrediction objects.
    """
    model = config["model"]
    provider = config["provider"]
    allowed_categories = config["allowed_categories"]
    allowed_priorities = config["allowed_priorities"]
    routing_rules = config["routing_rules"]
    reply_word_limit = config["reply_word_limit"]

    client = _get_client(provider)

    system_prompt = _build_system_prompt(
        allowed_categories, allowed_priorities, reply_word_limit
    )
    user_prompt = _build_user_prompt(tickets)
    prompt_hash = _hash_prompt(system_prompt + user_prompt)

    logger.info(f"Sending batch of {len(tickets)} tickets to {provider}/{model}...")

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )
        raw_content = response.choices[0].message.content or ""
        logger.info("LLM response received.")
    except Exception as exc:
        logger.error(f"LLM call failed: {exc}")
        _log_llm_call(
            llm_log_path, "TRIAGE_PREDICTED", provider, model,
            prompt_hash, "normalized_tickets.json", "FAILED"
        )
        raise

    # Parse → validate → fallback
    raw_predictions = _parse_llm_response(raw_content, tickets)

    _log_llm_call(
        llm_log_path, "TRIAGE_PREDICTED", provider, model,
        prompt_hash, "normalized_tickets.json", "triage_predictions.json"
    )

    predictions: List[TriagePrediction] = []
    ticket_id_map = {t.ticket_id: t for t in tickets}

    for raw_pred in raw_predictions:
        tid = raw_pred.get("ticket_id", "UNKNOWN")
        pred = validate_and_fix_prediction(
            raw_pred, allowed_categories, allowed_priorities,
            routing_rules, reply_word_limit, ticket_id=tid,
        )
        predictions.append(pred)

    # Fill in any tickets missed by the LLM
    predicted_ids = {p.ticket_id for p in predictions}
    for tid in ticket_id_map:
        if tid not in predicted_ids:
            logger.warning(f"LLM missed ticket {tid} → applying fallback")
            fallback = validate_and_fix_prediction(
                {"ticket_id": tid, "reason": "LLM did not return a prediction."},
                allowed_categories, allowed_priorities,
                routing_rules, reply_word_limit, ticket_id=tid,
            )
            predictions.append(fallback)

    logger.info(f"Validated {len(predictions)} predictions.")
    return predictions


# ---------------------------------------------------------------------------
# Response parser
# ---------------------------------------------------------------------------

def _parse_llm_response(
    content: str, tickets: List[NormalizedTicket]
) -> List[Dict[str, Any]]:
    """Parse LLM JSON; handle both plain array and object-wrapped responses."""
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        logger.error(f"LLM returned invalid JSON: {exc}")
        logger.error(f"Raw content (first 500 chars): {content[:500]}")
        return []

    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        for key in ("predictions", "tickets", "results", "triage", "items"):
            if key in parsed and isinstance(parsed[key], list):
                return parsed[key]
        if "ticket_id" in parsed:
            return [parsed]
        logger.error(f"Unexpected JSON structure: {list(parsed.keys())}")
        return []

    logger.error(f"LLM returned unexpected type: {type(parsed)}")
    return []


# ---------------------------------------------------------------------------
# JSONL logger
# ---------------------------------------------------------------------------

def _log_llm_call(
    log_path: str, stage: str, provider: str, model: str,
    prompt_hash: str, input_artifact: str, output_artifact: str,
) -> None:
    record = {
        "stage": stage,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "provider": provider,
        "model": model,
        "prompt_hash": prompt_hash,
        "input_artifacts": [input_artifact],
        "output_artifact": output_artifact,
    }
    append_jsonl(record, log_path)
    logger.debug(f"LLM call logged: stage={stage}, hash={prompt_hash}")
