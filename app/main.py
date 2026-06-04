"""
Meeting Summary Agent — FastAPI Application

Endpoints:
  GET  /health    → HealthResponse
  GET  /manifest  → ManifestResponse
  POST /invoke    → InvokeResponse

The /invoke pipeline:
  1. Validate InvokeRequest via Pydantic
  2. Run anomaly checks (empty transcript, no participants, duplicate meeting_id)
  3. Call Groq LLM for summarization and extraction
  4. Normalize and validate the LLM output
  5. Apply suggested_action priority rules
  6. Return InvokeResponse
"""

from __future__ import annotations

import logging
import time
from typing import List, Set

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.manifest import MANIFEST
from app.models import (
    ActionItem,
    HealthResponse,
    InvokeRequest,
    InvokeResponse,
    ManifestResponse,
    SummaryBlock,
)
import app.groq_client as groq_client

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_START_TIME = time.time()

app = FastAPI(
    title="Meeting Summary Agent",
    description=(
        "Accepts meeting transcripts, uses Groq LLM to generate structured summaries, "
        "extracts action items and decisions, and suggests follow-up steps."
    ),
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory set to detect duplicate meeting_id values within a session
_seen_meeting_ids: Set[str] = set()

# Minimum transcript length to attempt summarization
_MIN_TRANSCRIPT_LENGTH = 20

# ---------------------------------------------------------------------------
# Helper: anomaly checks
# ---------------------------------------------------------------------------

def _run_anomaly_checks(
    meeting_id: str,
    transcript: str,
    participants: List[str],
) -> List[str]:
    """Return a list of anomaly strings found in the meeting payload."""
    anomalies: List[str] = []

    if not transcript or len(transcript.strip()) < _MIN_TRANSCRIPT_LENGTH:
        anomalies.append(
            "transcript_too_short: transcript is missing or too short to summarize"
        )

    if not participants:
        anomalies.append("no_participants: participant list is empty")

    if meeting_id in _seen_meeting_ids:
        anomalies.append(
            f"duplicate_meeting_id: meeting_id '{meeting_id}' was already processed in this session"
        )

    return anomalies


# ---------------------------------------------------------------------------
# Helper: suggested_action priority rules
# ---------------------------------------------------------------------------

def _derive_suggested_action(
    anomalies: List[str],
    action_items: List[ActionItem],
    urgency_score: int,
    decisions: List[str],
    llm_suggested: str,
) -> str:
    """
    Override the LLM-suggested action with deterministic business rules.

    Priority (highest to lowest):
      1. Weak/missing transcript → Request clarification
      2. action_items exist → Assign action items
      3. High urgency (≥ 8) → Escalate unresolved issue
      4. Decisions exist but no action items → Send follow-up notes
      5. Otherwise → fall back to LLM suggestion (already validated)
    """
    if any("transcript_too_short" in a for a in anomalies):
        return "Request clarification"
    if action_items:
        return "Assign action items"
    if urgency_score >= 8:
        return "Escalate unresolved issue"
    if decisions and not action_items:
        return "Send follow-up notes"
    # LLM suggestion is already normalized by groq_client._normalize()
    return llm_suggested


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/health", response_model=HealthResponse, tags=["meta"])
def health() -> HealthResponse:
    """Return service status and real uptime since process start."""
    return HealthResponse(
        uptime_seconds=round(time.time() - _START_TIME, 2)
    )


@app.get("/manifest", response_model=ManifestResponse, tags=["meta"])
def manifest() -> ManifestResponse:
    """Return machine-readable agent metadata."""
    return ManifestResponse(**MANIFEST)


@app.post("/invoke", response_model=InvokeResponse, tags=["agent"])
def invoke(request: InvokeRequest) -> InvokeResponse:
    """
    Process a meeting transcript and return a structured summary.

    Steps:
      1. Anomaly checks
      2. Groq LLM call (skipped if transcript is too short)
      3. Build and return InvokeResponse
    """
    meeting = request.meeting
    anomalies = _run_anomaly_checks(
        meeting_id=meeting.meeting_id,
        transcript=meeting.transcript,
        participants=meeting.participants,
    )

    # Decide whether to call the LLM
    transcript_ok = not any("transcript_too_short" in a for a in anomalies)

    if transcript_ok:
        llm_data = groq_client.summarize_meeting(
            title=meeting.title,
            date=meeting.date,
            participants=meeting.participants,
            transcript=meeting.transcript,
            agenda=meeting.agenda,
            meeting_type_hint=meeting.meeting_type_hint,
        )
        # Surface any LLM-level error as an anomaly
        if "_llm_error" in llm_data:
            anomalies.append(f"llm_parse_error: {llm_data['_llm_error']}")
    else:
        # No point calling the LLM — build a minimal safe response
        llm_data = {
            "short_summary": "Transcript was too short to summarize.",
            "key_points": [],
            "action_items": [],
            "decisions": [],
            "meeting_type": "general",
            "urgency_score": 2,
            "follow_up_needed": False,
            "suggested_tags": [],
            "suggested_action": "Request clarification",
        }

    # Parse action items into typed models
    raw_action_items = llm_data.get("action_items", [])
    action_items: List[ActionItem] = []
    for item in raw_action_items:
        if isinstance(item, dict) and "owner" in item and "task" in item:
            action_items.append(
                ActionItem(
                    owner=item.get("owner", "Unknown"),
                    task=item.get("task", ""),
                    due_hint=item.get("due_hint"),
                    priority=item.get("priority", "medium"),
                )
            )

    decisions: List[str] = [
        d for d in llm_data.get("decisions", []) if isinstance(d, str)
    ]
    key_points: List[str] = [
        k for k in llm_data.get("key_points", []) if isinstance(k, str)
    ]

    urgency_score: int = llm_data.get("urgency_score", 3)
    follow_up_needed: bool = bool(action_items) or bool(decisions) or llm_data.get("follow_up_needed", False)

    suggested_action = _derive_suggested_action(
        anomalies=anomalies,
        action_items=action_items,
        urgency_score=urgency_score,
        decisions=decisions,
        llm_suggested=llm_data.get("suggested_action", "Send follow-up notes"),
    )

    # Mark meeting_id as seen (do this after checks so duplicate is still flagged)
    _seen_meeting_ids.add(meeting.meeting_id)

    logger.info(
        "Processed meeting_id=%s request_id=%s anomalies=%d",
        meeting.meeting_id,
        request.request_id,
        len(anomalies),
    )

    return InvokeResponse(
        request_id=request.request_id,
        status="processed",
        is_valid=len(anomalies) == 0,
        meeting_id=meeting.meeting_id,
        summary=SummaryBlock(
            short_summary=llm_data.get("short_summary", ""),
            key_points=key_points,
        ),
        action_items=action_items,
        decisions=decisions,
        meeting_type=llm_data.get("meeting_type", "general"),
        urgency_score=urgency_score,
        follow_up_needed=follow_up_needed,
        suggested_tags=llm_data.get("suggested_tags", []),
        anomalies=anomalies,
        suggested_action=suggested_action,
    )
