"""
Groq LLM client for the Meeting Summary Agent.

Responsibilities:
  - Initialize a single Groq client at import time using GROQ_API_KEY from .env
  - Expose summarize_meeting() which sends the transcript to the LLM and returns
    a validated dict matching the InvokeResponse fields produced by the model.

Fallback behaviour (documented):
  If the model returns malformed JSON or is missing required keys, a minimal
  valid fallback dict is returned with anomaly flag "llm_parse_error" so the
  caller can still produce a clean API response rather than a 500.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List

from dotenv import load_dotenv
from groq import Groq

load_dotenv()

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Client initialisation — one instance for the lifetime of the process
# ---------------------------------------------------------------------------

_api_key = os.getenv("GROQ_API_KEY")
if not _api_key:
    raise RuntimeError(
        "GROQ_API_KEY is not set. Add it to your .env file before starting the server."
    )

_client = Groq(api_key=_api_key)

# Model to use — fast and capable on Groq free tier
_MODEL = "llama-3.3-70b-versatile"

# ---------------------------------------------------------------------------
# Prompt template
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a precise meeting analysis assistant. Your job is to analyze a meeting transcript
and return a single, well-structured JSON object — nothing else.

Return ONLY valid JSON. Do not add markdown, code fences, or prose outside the JSON.

The JSON must have exactly these keys:
{
  "short_summary": "2-4 sentence summary of the meeting",
  "key_points": ["point 1", "point 2", ...],   // 3-5 items
  "action_items": [
    {"owner": "Name", "task": "what they need to do", "due_hint": "when or null", "priority": "low|medium|high"}
  ],
  "decisions": ["decision 1", "decision 2"],
  "meeting_type": "status-sync|planning|incident-review|customer-call|decision-review|general",
  "urgency_score": 5,        // integer 1-10
  "follow_up_needed": true,  // boolean
  "suggested_tags": ["tag1", "tag2"],  // 2-5 tags
  "suggested_action": "Send follow-up notes|Assign action items|Schedule follow-up meeting|Request clarification|Escalate unresolved issue"
}

Rules:
- Extract REAL owners from the transcript — do not fabricate names.
- urgency_score: 1-3 routine, 4-6 moderate, 7-9 important, 10 critical.
- follow_up_needed: true if any action items exist OR unresolved issues remain OR decisions need communication.
- suggested_action must be exactly one of the five listed values.
- If the transcript is too short or vague, set urgency_score to 2 and suggested_action to "Request clarification".
"""


def _build_user_message(
    title: str,
    date: str,
    participants: List[str],
    transcript: str,
    agenda: str | None = None,
    meeting_type_hint: str | None = None,
) -> str:
    parts = [
        f"Meeting title: {title}",
        f"Date: {date}",
        f"Participants: {', '.join(participants) if participants else 'Unknown'}",
    ]
    if agenda:
        parts.append(f"Agenda: {agenda}")
    if meeting_type_hint:
        parts.append(f"Meeting type hint: {meeting_type_hint}")
    parts.append(f"\nTranscript:\n{transcript}")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Required keys in model output
# ---------------------------------------------------------------------------

_REQUIRED_KEYS = {
    "short_summary",
    "key_points",
    "action_items",
    "decisions",
    "meeting_type",
    "urgency_score",
    "follow_up_needed",
    "suggested_tags",
    "suggested_action",
}

_VALID_MEETING_TYPES = {
    "status-sync", "planning", "incident-review",
    "customer-call", "decision-review", "general",
}

_VALID_SUGGESTED_ACTIONS = {
    "Send follow-up notes",
    "Assign action items",
    "Schedule follow-up meeting",
    "Request clarification",
    "Escalate unresolved issue",
}


def _fallback_response(reason: str) -> Dict[str, Any]:
    """Return a minimal valid dict when the LLM output cannot be parsed."""
    return {
        "short_summary": "Unable to generate summary due to a processing error.",
        "key_points": [],
        "action_items": [],
        "decisions": [],
        "meeting_type": "general",
        "urgency_score": 2,
        "follow_up_needed": False,
        "suggested_tags": [],
        "suggested_action": "Request clarification",
        "_llm_error": reason,  # surfaced as anomaly by the caller
    }


def _normalize(data: Dict[str, Any]) -> Dict[str, Any]:
    """Clamp and coerce values to safe defaults after parsing."""
    # Urgency score: ensure int, clamp 1-10
    try:
        data["urgency_score"] = max(1, min(10, int(data["urgency_score"])))
    except (TypeError, ValueError):
        data["urgency_score"] = 3

    # meeting_type: ensure it is one of the allowed values
    if data.get("meeting_type") not in _VALID_MEETING_TYPES:
        data["meeting_type"] = "general"

    # suggested_action: ensure it is one of the allowed values
    if data.get("suggested_action") not in _VALID_SUGGESTED_ACTIONS:
        data["suggested_action"] = "Send follow-up notes"

    # follow_up_needed: coerce to bool
    data["follow_up_needed"] = bool(data.get("follow_up_needed", False))

    # Lists: ensure they are lists
    for key in ("key_points", "action_items", "decisions", "suggested_tags"):
        if not isinstance(data.get(key), list):
            data[key] = []

    return data


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def summarize_meeting(
    title: str,
    date: str,
    participants: List[str],
    transcript: str,
    agenda: str | None = None,
    meeting_type_hint: str | None = None,
) -> Dict[str, Any]:
    """
    Call the Groq LLM and return a structured dict with summary fields.

    On success: returns a dict with all _REQUIRED_KEYS populated.
    On failure: returns a fallback dict with an '_llm_error' key set.
    """
    user_message = _build_user_message(
        title=title,
        date=date,
        participants=participants,
        transcript=transcript,
        agenda=agenda,
        meeting_type_hint=meeting_type_hint,
    )

    try:
        completion = _client.chat.completions.create(
            model=_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
            max_tokens=1024,
        )

        raw_content = completion.choices[0].message.content
        data: Dict[str, Any] = json.loads(raw_content)

    except json.JSONDecodeError as exc:
        logger.error("Groq returned non-JSON content: %s", exc)
        return _fallback_response(f"JSON parse error: {exc}")
    except Exception as exc:  # noqa: BLE001
        logger.error("Groq API call failed: %s", exc)
        return _fallback_response(f"API error: {exc}")

    # Validate required keys
    missing = _REQUIRED_KEYS - data.keys()
    if missing:
        logger.warning("LLM response missing keys: %s", missing)
        return _fallback_response(f"Missing keys in LLM response: {missing}")

    return _normalize(data)
