"""
Static manifest payload for the Meeting Summary Agent.

Imported by app/main.py and returned from GET /manifest.
"""

MANIFEST = {
    "agent_name": "Meeting Summary Agent",
    "agent_id": "demo-meeting-summary-agent",
    "description": (
        "Summarizes meeting transcripts, extracts action items and decisions, "
        "and suggests next steps."
    ),
    "protocol_type": "http",
    "endpoint_url": "http://localhost:8000/invoke",
    "owner_domain": "demo.local",
    "capabilities": [
        "meeting-summarization",
        "action-item-extraction",
        "decision-tracking",
    ],
    "input_formats": ["json", "txt"],
    "output_formats": ["json"],
    "tags": ["meeting", "summary", "action-items", "decisions", "demo"],
}
