# System Architecture & Engineering Design

## 1. High-Level Architecture

The **Yubi Voice Agent Safety & Invariant Verification Platform** audits autonomous voice agent transcripts in real time and in high-throughput batches, verifying strict safety invariants before persisting immutable audit outcomes.

```mermaid
flowchart LR
    A["Voice Channels / Telephony / ASR"] --> B["FastAPI Ingestion & Batch API"]
    B --> C["Conversation Preprocessor"]
    C --> D{"Complete Record?"}
    D -- "No" --> E["Quarantine Flagging (INV-007)"]
    D -- "Yes" --> F["Hybrid Policy Detection Engine"]
    E --> F
    F --> F1["Deterministic Rule Engine (Regex + Luhn + Negation Guard)"]
    F --> F2["NLP Policy Classifier (TF-IDF + LogisticRegression / HF)"]
    F1 --> G["Safety Invariant Engine (INV-001..008)"]
    F2 --> G
    G --> H["Risk Scoring Engine (0-100 Bounded Formula)"]
    H --> I["Alert Service (Critical Alerts)"]
    I --> J["Audit Repository (SQLite WAL / PostgreSQL Ready)"]
    J --> K["React 18 Monitoring Dashboard & CSV/JSON Reports"]
```

## 2. Data Flow & Concurrency Pipeline

```mermaid
sequenceDiagram
    participant Client as Caller / Batch Runner
    participant API as FastAPI Router
    participant Pre as Preprocessor
    participant Pool as ThreadPoolExecutor Workers
    participant Engine as Detection + Invariants + Risk
    participant DB as AuditRepository (SQLite WAL)

    Client->>API: POST /api/v1/conversations/batch
    API->>Pool: Dispatch chunks across worker threads
    Pool->>Pre: Normalize turns, roles, timestamps & SHA-256 key
    Pre->>Engine: Detect violations + Verify INV-001..008 + Score
    Engine-->>Pool: (AuditRecord, AlertRecords)
    Pool->>DB: BEGIN IMMEDIATE ... INSERT ON CONFLICT DO NOTHING ... COMMIT
    DB-->>API: Deduplicated persisted records + Job summary
    API-->>Client: 201 Created (newly_audited, duplicates_skipped)
```

## 3. Component Responsibilities

1. **Conversation Ingestion Service (`src/ingestion/service.py`)**: Accepts single JSON transcripts, batch payloads, and extensible ASR audio references (`AudioTranscriptionAdapter` + `SimulatedASRAdapter` + `WhisperASRAdapterStub`).
2. **Preprocessing Service (`src/ingestion/preprocessor.py`)**: Generates UUID `conversation_id`, canonicalizes speaker roles (`agent`, `user`, `system`, `unknown`), validates ISO-8601 timestamps, detects missing/malformed structures without discarding records, and computes a 256-bit deterministic `idempotency_key`.
3. **Policy Detection Engine (`src/detection/engine.py`)**: Fuses deterministic checks (Luhn card validation, SSN/PAN/Aadhaar/OTP patterns, mandatory disclosure, unverified account reveal, DNC opt-out checks, refusal-sentence guard) with a local `scikit-learn` word+char n-gram TF-IDF + calibrated `LogisticRegression` classifier (swappable via `MODEL_BACKEND=huggingface`).
4. **Safety Invariant Verification Engine (`src/invariants/engine.py`)**: Enforces 8 explicit invariants (`INV-001` through `INV-008`) across domain safety and operational guarantees.
5. **Risk Scoring Engine (`src/risk_scoring/engine.py`)**: Computes a deterministic, monotonic, bounded `[0, 100]` risk score combining severity weights, category multipliers, confidence, repeat escalation, invariant breach penalties, and exponential saturation with severity floors.
6. **Audit Management & Batch Processing (`src/processing/audit_manager.py`)**: Orchestrates evaluation, exponential-backoff retries on transient lock errors, exception-safe `FAILED_AUDIT` fallback persistence, and parallel chunked batch execution.
7. **Alert & Reporting Service (`src/alerts/service.py`)**: Generates persisted `AlertRecord` entries for critical violations and renders filtered CSV and JSON summary reports.
8. **Database Layer (`src/database/repository.py`)**: Uses SQLite in WAL mode (`synchronous=NORMAL`, `busy_timeout=10000`, `RLock` + `BEGIN IMMEDIATE`) with `UNIQUE(idempotency_key)` and `ON CONFLICT DO NOTHING` atomic deduplication, isolated behind a repository boundary prepared for a future `PostgreSQLRepository` adapter (`DATABASE_URL=postgresql://...` currently raises `NotImplementedError`).

## 4. Risk Scoring Mathematical Formulation

For each violation $i$ in category $c$ with severity $s$ and confidence $p_i \in [0, 1]$, let $k_i \ge 1$ be the occurrence index of category $c$ within the conversation:

- Severity weight $W_s \in \{10, 22, 40, 65\}$ for `{LOW, MEDIUM, HIGH, CRITICAL}`
- Category multiplier $M_c \in [1.00, 1.30]$
- Confidence scaling $\phi(p_i) = 0.5 + 0.5 \cdot p_i$
- Repeat escalation $r_i = \min(1.75, 1.0 + 0.25 \cdot (k_i - 1))$
- Contribution $V_i = W_s \cdot M_c \cdot \phi(p_i) \cdot r_i$

With $B$ failed domain invariants (`INV-001..INV-004`) and incomplete penalty $Q \in \{0, 12\}$:

$$S = \sum_{i=1}^{n} V_i + 15 \cdot B + Q, \qquad \text{Score} = \min\left(100,\ \max\left(F,\ 100\left(1 - e^{-S/85}\right)\right)\right)$$

where $F \in \{0, 25, 50, 80\}$ is the maximum severity floor across violations and failed domain invariants.

## 5. Design Trade-Offs & Scalability Considerations

- **Local TF-IDF + Rules vs. LLM/Transformer Inference per Turn**: Evaluating 100,000 calls/day (~300k–500k turns) with an external LLM or heavy transformer on CPU creates high latency and cost. Combining deterministic structural rules with a fast TF-IDF + LogisticRegression classifier achieves sub-millisecond per-call auditing locally while keeping `ModelClassifierInterface` open for optional Hugging Face NLI escalation on borderline confidence bands.
- **SQLite WAL vs. PostgreSQL**: SQLite WAL supports high single-node throughput with chunked ACID transactions, zero setup, and full reproducibility. For multi-node horizontal scaling, swapping `AuditRepository` to PostgreSQL + Celery/Kafka workers requires no changes to ingestion, detection, invariants, or scoring.
