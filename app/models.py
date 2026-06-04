"""
Pydantic models for the Meeting Summary Agent.

Covers all request / response shapes for:
  - GET /health
  - GET /manifest
  - POST /invoke
"""

from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# /health
# ---------------------------------------------------------------------------

class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "meeting-summary-agent"
    version: str = "0.1.0"
    uptime_seconds: float


# ---------------------------------------------------------------------------
# /manifest
# ---------------------------------------------------------------------------

class ManifestResponse(BaseModel):
    agent_name: str
    agent_id: str
    description: str
    protocol_type: str
    endpoint_url: str
    owner_domain: str
    capabilities: List[str]
    input_formats: List[str]
    output_formats: List[str]
    tags: List[str]


# ---------------------------------------------------------------------------
# /invoke — request
# ---------------------------------------------------------------------------

class MeetingPayload(BaseModel):
    meeting_id: str = Field(..., description="Unique meeting identifier")
    title: str = Field(..., description="Meeting title")
    date: str = Field(..., description="Meeting date (YYYY-MM-DD or descriptive)")
    participants: List[str] = Field(..., description="List of participant names")
    transcript: str = Field(..., description="Raw meeting transcript or notes")
    source: str = Field(..., description="Source of the transcript, e.g. 'manual-notes'")

    # Optional enrichment fields
    duration_minutes: Optional[int] = None
    team: Optional[str] = None
    project: Optional[str] = None
    agenda: Optional[str] = None
    meeting_type_hint: Optional[str] = None


class InvokeRequest(BaseModel):
    request_id: str = Field(..., description="Unique request identifier")
    meeting: MeetingPayload


# ---------------------------------------------------------------------------
# /invoke — response building blocks
# ---------------------------------------------------------------------------

class SummaryBlock(BaseModel):
    short_summary: str
    key_points: List[str]


class ActionItem(BaseModel):
    owner: str
    task: str
    due_hint: Optional[str] = None
    priority: Optional[str] = "medium"


# ---------------------------------------------------------------------------
# /invoke — full response
# ---------------------------------------------------------------------------

class InvokeResponse(BaseModel):
    request_id: str
    status: str = "processed"
    is_valid: bool
    meeting_id: str
    summary: SummaryBlock
    action_items: List[ActionItem]
    decisions: List[str]
    meeting_type: str
    urgency_score: int = Field(..., ge=1, le=10)
    follow_up_needed: bool
    suggested_tags: List[str]
    anomalies: List[str]
    suggested_action: str
