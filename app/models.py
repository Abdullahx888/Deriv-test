"""
models.py — Pydantic data models for the triage pipeline.
"""
from typing import Optional
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Input models
# ---------------------------------------------------------------------------

class RawTicket(BaseModel):
    ticket_id: str
    subject: str
    message: str
    channel: str
    created_at: str


class NormalizedTicket(BaseModel):
    ticket_id: str
    subject: str
    message: str
    channel: str
    created_at: str
    text_for_model: str
    char_count: int


# ---------------------------------------------------------------------------
# LLM / triage models
# ---------------------------------------------------------------------------

class TriagePrediction(BaseModel):
    ticket_id: str
    category: str
    priority: str
    reason: str
    suggested_reply: str
    confidence: float = Field(ge=0.0, le=1.0)
    route_to: Optional[str] = None          # filled in Python, not by LLM
    was_overridden: bool = False


# ---------------------------------------------------------------------------
# Review / override models
# ---------------------------------------------------------------------------

class ReviewOverride(BaseModel):
    ticket_id: str
    category: str
    priority: str


# ---------------------------------------------------------------------------
# Final output models
# ---------------------------------------------------------------------------

class FinalQueueItem(BaseModel):
    ticket_id: str
    final_category: str
    final_priority: str
    final_route_to: str
    suggested_reply: str
    was_overridden: bool


class EscalationItem(BaseModel):
    ticket_id: str
    reason: str
    category: str
    priority: str
    confidence: float
