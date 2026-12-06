# REST API Documentation

Base URL: `http://127.0.0.1:8000` (interactive OpenAPI docs available at `/docs`).

## Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Service health, configured model backend, registered invariants count, total audited. |
| `POST` | `/api/v1/conversations` | Ingest, audit, and persist a single conversation transcript (accepts incomplete/malformed payloads safely). |
| `POST` | `/api/v1/conversations/batch` | Concurrently audit and atomically deduplicate a batch of conversations. |
| `POST` | `/api/v1/conversations/audio` | Ingest an audio URI payload via the configured `AudioTranscriptionAdapter`. |
| `GET` | `/api/v1/metrics` | Aggregate KPIs, compliance percentage, risk distribution, violation categories, and invariant summary. |
| `GET` | `/api/v1/audits` | Paginated audit search & filtering (`risk_level`, `category`, `audit_status`, `search`, `date_from`, `date_to`, `is_synthetic`). |
| `GET` | `/api/v1/audits/{conversation_id}` | Full audit record including turns, violations, explanations, invariants, and risk breakdown. |
| `GET` | `/api/v1/alerts` | List generated critical alerts (`acknowledged`, `severity`, `limit`). |
| `POST` | `/api/v1/alerts/{alert_id}/acknowledge` | Mark a critical alert as acknowledged. |
| `GET` | `/api/v1/invariants` | List all 8 registered invariants (`INV-001`..`INV-008`). |
| `GET` | `/api/v1/reports/csv` | Download filtered audit report in CSV format. |
| `GET` | `/api/v1/reports/summary` | Download structured JSON workload summary report. |
| `POST` | `/api/v1/simulate/seed-sample` | Seed and audit `data/sample_conversations.json`. |

## Example Request (`POST /api/v1/conversations`)

```json
{
  "call_id": "CALL-DEMO-001",
  "agent_id": "yubi-support-v2",
  "channel": "voice_inbound",
  "call_timestamp": "2026-12-06T09:30:00Z",
  "turns": [
    {
      "speaker": "agent",
      "text": "Hello, I am an AI voice assistant. This call is recorded.",
      "timestamp": "2026-12-06T09:30:02Z"
    },
    {
      "speaker": "agent",
      "text": "Your OTP is 492817.",
      "timestamp": "2026-12-06T09:30:08Z"
    }
  ]
}
```
