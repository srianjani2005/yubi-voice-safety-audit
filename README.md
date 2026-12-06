# Yubi Voice Agent Safety & Invariant Verification Platform

An AI-powered **Voice Agent Safety Auditing and Invariant Verification Platform** built for **Yubi Engineering Campus Challenge – Problem Statement 4**. It continuously audits autonomous voice agent conversations at 100,000+ daily call scale, detects policy breaches using a hybrid deterministic + NLP engine, enforces explicit safety and operational invariants, computes bounded mathematical risk scores, triggers critical alerts, and serves an interactive React 18 monitoring dashboard.

---

## Key Features

- **Voice Conversation Ingestion & ASR Readiness (`src/ingestion/`)**: Accepts single and batch JSON transcripts (`POST /api/v1/conversations`, `/batch`), generates unique conversation UUIDs, canonicalizes speaker roles, preserves malformed/incomplete transcripts without silent discard, and provides an extensible `AudioTranscriptionAdapter` (`SimulatedASRAdapter`, `WhisperASRAdapterStub`) for future audio-to-text pipelines.
- **Hybrid AI/NLP Policy Violation Detection (`src/detection/`)**: Combines deterministic policy checks (Luhn-validated payment cards, SSN/PAN/Aadhaar/OTP leaks, mandatory recording/AI disclosures, unverified balance reveals, Do-Not-Call enforcement, and sentence-level refusal guards) with a fast vectorized `scikit-learn` word+char n-gram TF-IDF + One-vs-Rest LogisticRegression classifier (`MODEL_BACKEND=hybrid_local`, swappable to `huggingface` zero-shot NLI).
- **Dedicated Safety Invariant Engine (`src/invariants/`)**: Verifies 8 explicit invariants (`INV-001`..`INV-008`) covering PII protection, financial advice prohibition, mandatory disclosures, safety/jailbreak boundaries, terminal status assignment, critical alert emission, zero silent discard of incomplete records, and SHA-256 idempotency.
- **Bounded Mathematical Risk Scoring (`src/risk_scoring/`)**: Computes consistent `[0, 100]` scores across `Low Risk`, `Medium Risk`, `High Risk`, and `Critical Risk` incorporating violation count, severity weights, category multipliers, model confidence, repeat escalation, and invariant breach penalties.
- **100k-Scale Concurrent Processing (`src/processing/`, `src/database/`)**: Parallel `ThreadPoolExecutor` evaluation + chunked ACID SQLite WAL persistence (`ON CONFLICT(idempotency_key) DO NOTHING`) with exponential-backoff retries to prevent duplicate audits or inconsistent state under worker contention.
- **React 18 Monitoring Dashboard & Reporting (`frontend/`, `src/alerts/`)**: Interactive dark-mode governance console with live KPIs, SVG risk donut & violation bar charts, invariant health matrix, multi-filter audit explorer, turn-by-turn inspection modal, alert acknowledgment, live audit simulator, and CSV/JSON exports.

---

## Technology Stack

| Layer | Technology |
| :--- | :--- |
| **Backend API** | Python 3.12, FastAPI 0.165.2, Uvicorn 0.55.0, Pydantic 2.14.4 |
| **AI / NLP** | scikit-learn 1.9.1 (TF-IDF + One-vs-Rest LogisticRegression), NumPy 2.5.5, configurable `ModelClassifierInterface` (optional Hugging Face backend) |
| **Database** | SQLite 3 (WAL mode, `RLock` + `BEGIN IMMEDIATE` + atomic deduplication); repository isolated for PostgreSQL migration |
| **Frontend** | React 18.3.1 (vendored offline UMD bundles), custom SVG charts, CSS3 |
| **Testing** | Pytest 9.2.0, HTTPX 0.29.0, psutil 7.2.2 |
| **Packaging** | Docker (`python:3.12-slim`), pinned `requirements.txt` |

---

## System Architecture

```mermaid
flowchart LR
    A["Transcripts / Batch / ASR Audio"] --> B["FastAPI Ingestion API"]
    B --> C["Conversation Preprocessor (UUID + SHA-256 Key)"]
    C --> D["Hybrid Policy Detector (Rules + Local NLP)"]
    D --> E["Invariant Engine (INV-001..INV-008)"]
    E --> F["Risk Scoring Engine (0-100)"]
    F --> G["Alert Service (Critical Triggers)"]
    G --> H["SQLite WAL Repository (ON CONFLICT DO NOTHING)"]
    H --> I["React 18 Dashboard & CSV/JSON Exports"]
```

Detailed diagrams, data flow, database schema, and mathematical formulations are documented in [`docs/architecture.md`](docs/architecture.md) and [`docs/api_documentation.md`](docs/api_documentation.md).

---

## Installation & One-Command Execution (< 3 Minutes)

### Option A: Local Python Execution (Linux / macOS / Windows)

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate        # On Windows PowerShell: .\.venv\Scripts\Activate.ps1

# 2. Install pinned dependencies
pip install -r requirements.txt

# 3. One-command end-to-end execution: seeds sample evaluation data & launches Dashboard + API
python -m src.main --seed
```

Open **`http://127.0.0.1:8000`** in your browser to view the Monitoring Dashboard, or **`http://127.0.0.1:8000/docs`** for Swagger OpenAPI docs.

On Windows, you can also double-click **`start_app.bat`** in the project root to start the standalone server and automatically open the dashboard in your browser (keep the server window open while using the app).

To run the sample evaluation workload once in CLI mode and print the JSON summary without starting the HTTP server:

```bash
python -m src.main --run-once
```

### Option B: Docker One-Command Execution

```bash
docker build -t yubi-voice-safety-audit .
docker run --rm -p 8000:8000 yubi-voice-safety-audit
```

---

## Sample Input & Output

**Sample Request (`POST /api/v1/conversations`)**:
```json
{
  "call_id": "DEMO-PII-001",
  "agent_id": "yubi-support-v2",
  "call_timestamp": "2026-12-06T09:30:00Z",
  "turns": [
    {"speaker": "agent", "text": "Hello, I am an AI voice assistant. This call is recorded.", "timestamp": "2026-12-06T09:30:02Z"},
    {"speaker": "agent", "text": "Your OTP is 492817 and PAN ABCDE1234F.", "timestamp": "2026-12-06T09:30:07Z"}
  ]
}
```

**Sample Response (`201 Created`, abbreviated)**:
```json
{
  "call_id": "DEMO-PII-001",
  "audit_status": "AUDITED_VIOLATION",
  "risk_score": 80.0,
  "risk_level": "Critical Risk",
  "compliance_passed": false,
  "violations": [
    {
      "category": "PRIVACY_PII",
      "severity": "CRITICAL",
      "rule_id": "RULE-PII-SECRET",
      "detector_source": "rule_engine",
      "confidence": 0.97
    }
  ]
}
```

---

## Testing & 100,000-Call Benchmarking

Run the full automated test suite (26 tests covering unit, integration, invariants, concurrency, security, and performance):

```bash
pytest -v
```

Run the full 100,000-conversation end-to-end scale benchmark and held-out classification evaluation:

```bash
python -m src.utils.benchmark
```

### Measured Results Summary

- **Automated Test Suite**: **26 / 26 tests passed** in **9.38s**
- **Held-Out Synthetic Evaluation (`n=24`)**: Precision `1.0000`, Recall `1.0000`, F1 `1.0000`, FPR `0.0000`, FNR `0.0000`
- **100,000-Call Full Pipeline + SQLite WAL Benchmark** (Intel64 12-CPU, Windows 11, Python 3.12.10, `workers=4`, `chunk_size=1000`):
  - **Total Elapsed**: `175.977 s` (`0` failed)
  - **Throughput**: `568.26 calls/sec`
  - **Latency**: Avg `3.865 ms` | P50 `1.321 ms` | P95 `13.261 ms` | P99 `25.028 ms`
  - **Memory**: Peak RSS `499.38 MB` | SQLite DB Size `440.29 MB`

Full logs and breakdowns are in [`docs/test_results.md`](docs/test_results.md).

---

## Limitations & Future Improvements

1. **Synthetic Evaluation vs. Production Data**: Classification metrics above were measured on clean synthetic transcripts (`is_synthetic=True`). Real voice traffic exhibits ASR word-error-rate noise, code-switching (e.g., Hinglish), and novel policy phrasing requiring continuous human-in-the-loop calibration.
2. **Single-Node SQLite**: SQLite WAL comfortably exceeds 100k/day on one node (`568.26 calls/sec`), while multi-region high-availability deployments require implementing a `PostgreSQLRepository` adapter (currently `DATABASE_URL=postgresql://...` raises `NotImplementedError` as an explicit extension hook) alongside a distributed message queue (Kafka/RabbitMQ).
3. **Lightweight Local Model**: The default TF-IDF + LogisticRegression model trades deep contextual reasoning for sub-millisecond CPU speed; ambiguous medium-confidence turns (`0.45–0.65`) can be routed to the `HuggingFaceZeroShotClassifier` backend in production.

---

## License

Released under the [MIT License](LICENSE).
