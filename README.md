# Meeting Summary Agent

A standalone **FastAPI** demo agent that accepts meeting transcripts, uses **Groq LLM** to generate structured summaries, extracts action items and decisions, and returns clean JSON output.

> **Powered by Groq** — uses `llama-3.3-70b-versatile` for fast, high-quality meeting analysis.

---

## What it does

- Accepts a raw meeting transcript or notes as JSON
- Summarizes the meeting in 2–4 sentences
- Extracts key points, action items (with owners and due hints), and decisions
- Classifies the meeting type, scores urgency, and suggests a follow-up action
- Detects anomalies (empty transcript, no participants, duplicate meetings)
- Returns a fully structured JSON response validated with Pydantic

---

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Service status and uptime |
| `GET` | `/manifest` | Machine-readable agent metadata |
| `POST` | `/invoke` | Process a meeting and return a structured summary |
| `GET` | `/docs` | Interactive Swagger UI |

---

## Output field explanations

| Field | Description |
|-------|-------------|
| `meeting_type` | One of `status-sync`, `planning`, `incident-review`, `customer-call`, `decision-review`, `general` — classified by the LLM from the transcript content |
| `urgency_score` | Integer 1–10. 1–3 = routine, 4–6 = moderate, 7–9 = important, 10 = critical. Inferred from transcript tone and keywords |
| `follow_up_needed` | `true` if any action items exist, unresolved issues remain, or decisions need communication |
| `suggested_tags` | 2–5 short tags derived from meeting content (e.g. `product`, `staging`, `roadmap`) |
| `suggested_action` | One deterministic follow-up suggestion based on meeting content and anomalies |
| `anomalies` | List of flagged issues (empty transcript, no participants, duplicate meeting ID) |

---

## Manifest

```json
{
  "agent_name": "Meeting Summary Agent",
  "agent_id": "demo-meeting-summary-agent",
  "description": "Summarizes meeting transcripts, extracts action items and decisions, and suggests next steps.",
  "protocol_type": "http",
  "endpoint_url": "http://localhost:8000/invoke",
  "owner_domain": "demo.local",
  "capabilities": [
    "meeting-summarization",
    "action-item-extraction",
    "decision-tracking"
  ],
  "input_formats": ["json", "txt"],
  "output_formats": ["json"],
  "tags": ["meeting", "summary", "action-items", "decisions", "demo"]
}
```

---

## Sample meeting payload

```json
{
  "request_id": "req_001",
  "meeting": {
    "meeting_id": "MTG-1001",
    "title": "Weekly Product Sync",
    "date": "2026-06-04",
    "participants": ["Samarth", "Anu", "Rahul"],
    "transcript": "Samarth said the onboarding bug is fixed. Anu will verify staging by Friday. Rahul asked for dashboard metrics in the next sprint. Team agreed to defer audit logs to phase 2.",
    "source": "manual-notes"
  }
}
```

---

## Local run instructions

```bash
# 1. Clone the repo
git clone https://github.com/your-org/demo-meeting-summary-agent.git
cd demo-meeting-summary-agent

# 2. Create and activate a virtual environment
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Add your Groq API key to .env
echo GROQ_API_KEY=your_key_here > .env

# 5. Start the server
uvicorn app.main:app --reload
```

Open [http://localhost:8000/docs](http://localhost:8000/docs) for the interactive API docs.

---

## Docker run instructions

```bash
# Build
docker build -t meeting-summary-agent .

# Run (pass .env for secrets)
docker run --env-file .env -p 8000:8000 meeting-summary-agent
```

---

## curl example

```bash
curl -X POST "http://127.0.0.1:8000/invoke" \
  -H "Content-Type: application/json" \
  -d '{
    "request_id": "req_001",
    "meeting": {
      "meeting_id": "MTG-1001",
      "title": "Weekly Product Sync",
      "date": "2026-06-04",
      "participants": ["Samarth", "Anu", "Rahul"],
      "transcript": "Samarth said the onboarding bug is fixed. Anu will verify staging by Friday. Rahul asked for dashboard metrics in the next sprint. Team agreed to defer audit logs to phase 2.",
      "source": "manual-notes"
    }
  }'
```

---

## Running tests

```bash
pytest tests/ -v
```

Tests mock the Groq client — no real API calls are made during testing.

---

## LLM fallback behaviour

If the Groq API returns malformed JSON or is temporarily unavailable, the agent returns a minimal valid response and surfaces a `llm_parse_error` anomaly in the `anomalies` field. The API always returns a valid JSON response — it never surfaces a raw 500 error from the LLM layer.

---

## Non-goals (first version)

- No database or persistent storage
- No authentication
- No file uploads or audio transcription
- No vector databases or dashboards
- No multi-agent orchestration
