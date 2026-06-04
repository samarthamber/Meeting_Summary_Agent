"""
Tests for the Meeting Summary Agent.

Strategy:
  - Groq client is mocked so tests run fast and deterministically
    without hitting the real API.
  - The mock returns a fixed LLM dict that matches the expected schema.
  - A fresh FastAPI TestClient is used for each test that needs a clean
    in-memory seen_meeting_ids state.
"""

from __future__ import annotations

import importlib
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Shared mock LLM response — represents a clean Groq output
# ---------------------------------------------------------------------------

MOCK_LLM_RESPONSE = {
    "short_summary": "The team reviewed onboarding progress and assigned staging verification.",
    "key_points": [
        "Onboarding bug was reported as fixed.",
        "Staging verification was assigned to Anu by Friday.",
        "Dashboard metrics were requested for the next sprint.",
        "Audit logs deferred to phase 2.",
    ],
    "action_items": [
        {
            "owner": "Anu",
            "task": "Verify onboarding fix on staging",
            "due_hint": "Friday",
            "priority": "medium",
        }
    ],
    "decisions": ["Defer audit logs to phase 2."],
    "meeting_type": "status-sync",
    "urgency_score": 4,
    "follow_up_needed": True,
    "suggested_tags": ["product", "staging", "metrics"],
    "suggested_action": "Assign action items",
}

SAMPLE_MEETING = {
    "request_id": "req_test_001",
    "meeting": {
        "meeting_id": "MTG-TEST-001",
        "title": "Weekly Product Sync",
        "date": "2026-06-04",
        "participants": ["Samarth", "Anu", "Rahul"],
        "transcript": (
            "Samarth said the onboarding bug is fixed. "
            "Anu will verify staging by Friday. "
            "Rahul asked for dashboard metrics in the next sprint. "
            "Team agreed to defer audit logs to phase 2."
        ),
        "source": "manual-notes",
    },
}


def _fresh_client() -> TestClient:
    """
    Return a TestClient backed by a freshly-imported main module.

    This resets the in-memory _seen_meeting_ids set so duplicate-detection
    tests work correctly regardless of test order.
    """
    import app.main as main_module

    # Reset the in-memory state between tests
    main_module._seen_meeting_ids.clear()
    return TestClient(main_module.app)


# ---------------------------------------------------------------------------
# /health
# ---------------------------------------------------------------------------

def test_health_returns_200():
    client = _fresh_client()
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "meeting-summary-agent"
    assert "uptime_seconds" in data
    assert data["uptime_seconds"] >= 0


# ---------------------------------------------------------------------------
# /manifest
# ---------------------------------------------------------------------------

def test_manifest_returns_expected_fields():
    client = _fresh_client()
    response = client.get("/manifest")
    assert response.status_code == 200
    data = response.json()

    required_fields = [
        "agent_name", "agent_id", "description", "protocol_type",
        "endpoint_url", "owner_domain", "capabilities",
        "input_formats", "output_formats", "tags",
    ]
    for field in required_fields:
        assert field in data, f"Missing manifest field: {field}"

    assert "meeting-summarization" in data["capabilities"]
    assert "action-item-extraction" in data["capabilities"]
    assert "decision-tracking" in data["capabilities"]


# ---------------------------------------------------------------------------
# /invoke — happy path
# ---------------------------------------------------------------------------

@patch("app.groq_client.summarize_meeting", return_value=MOCK_LLM_RESPONSE)
def test_valid_invoke_returns_summary_and_action_items(mock_llm):
    client = _fresh_client()
    response = client.post("/invoke", json=SAMPLE_MEETING)
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "processed"
    assert data["is_valid"] is True
    assert data["meeting_id"] == "MTG-TEST-001"
    assert data["summary"]["short_summary"] != ""
    assert len(data["summary"]["key_points"]) > 0
    assert len(data["action_items"]) > 0
    assert data["action_items"][0]["owner"] == "Anu"


# ---------------------------------------------------------------------------
# /invoke — urgency score and meeting type
# ---------------------------------------------------------------------------

@patch("app.groq_client.summarize_meeting", return_value=MOCK_LLM_RESPONSE)
def test_urgency_score_and_meeting_type_present(mock_llm):
    client = _fresh_client()
    response = client.post("/invoke", json=SAMPLE_MEETING)
    assert response.status_code == 200
    data = response.json()

    assert "urgency_score" in data
    assert 1 <= data["urgency_score"] <= 10
    assert "meeting_type" in data
    assert data["meeting_type"] in {
        "status-sync", "planning", "incident-review",
        "customer-call", "decision-review", "general",
    }


# ---------------------------------------------------------------------------
# /invoke — duplicate meeting detection
# ---------------------------------------------------------------------------

@patch("app.groq_client.summarize_meeting", return_value=MOCK_LLM_RESPONSE)
def test_duplicate_meeting_id_triggers_anomaly(mock_llm):
    client = _fresh_client()

    # First call — should succeed cleanly
    r1 = client.post("/invoke", json=SAMPLE_MEETING)
    assert r1.status_code == 200
    assert r1.json()["is_valid"] is True

    # Second call with same meeting_id — should flag anomaly
    r2 = client.post("/invoke", json=SAMPLE_MEETING)
    assert r2.status_code == 200
    data = r2.json()
    assert data["is_valid"] is False
    assert any("duplicate_meeting_id" in a for a in data["anomalies"])


# ---------------------------------------------------------------------------
# /invoke — missing / short transcript triggers anomaly
# ---------------------------------------------------------------------------

@patch("app.groq_client.summarize_meeting", return_value=MOCK_LLM_RESPONSE)
def test_short_transcript_triggers_anomaly(mock_llm):
    client = _fresh_client()
    payload = {
        "request_id": "req_short",
        "meeting": {
            "meeting_id": "MTG-SHORT-001",
            "title": "Empty Meeting",
            "date": "2026-06-04",
            "participants": ["Samarth"],
            "transcript": "Hi.",          # too short
            "source": "manual-notes",
        },
    }
    response = client.post("/invoke", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["is_valid"] is False
    assert any("transcript_too_short" in a for a in data["anomalies"])
    assert data["suggested_action"] == "Request clarification"


# ---------------------------------------------------------------------------
# /invoke — empty participants triggers anomaly
# ---------------------------------------------------------------------------

@patch("app.groq_client.summarize_meeting", return_value=MOCK_LLM_RESPONSE)
def test_empty_participants_triggers_anomaly(mock_llm):
    client = _fresh_client()
    payload = {
        "request_id": "req_noparts",
        "meeting": {
            "meeting_id": "MTG-NOPARTS-001",
            "title": "Ghost Meeting",
            "date": "2026-06-04",
            "participants": [],            # empty
            "transcript": (
                "Discussed the product roadmap and assigned tasks to various team members. "
                "Decided to push release to next month."
            ),
            "source": "manual-notes",
        },
    }
    response = client.post("/invoke", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["is_valid"] is False
    assert any("no_participants" in a for a in data["anomalies"])


# ---------------------------------------------------------------------------
# /invoke — missing required fields fail Pydantic validation
# ---------------------------------------------------------------------------

def test_missing_request_id_returns_422():
    client = _fresh_client()
    payload = {
        # request_id deliberately omitted
        "meeting": {
            "meeting_id": "MTG-INVALID",
            "title": "Broken",
            "date": "2026-06-04",
            "participants": ["Samarth"],
            "transcript": "Some content here to pass length check.",
            "source": "manual-notes",
        },
    }
    response = client.post("/invoke", json=payload)
    assert response.status_code == 422
