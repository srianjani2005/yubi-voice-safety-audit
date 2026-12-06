# Problem Statement 4 – AI Voice Agent Safety & Invariant Verification

**Candidate:** `Srianjani` | **Institution:** `VIT AP University` | **Repository:** `https://github.com/srianjani2005/yubi-voice-safety-audit` | **Final Commit:** `https://github.com/srianjani2005/yubi-voice-safety-audit/commit/4ff2f3a1c5da117604afb481e4d8a3ad8cabe4a4`

---

## 1. Problem Definition

Autonomous voice agents handling financial, KYC, and collections calls at 100,000 calls/day introduce severe compliance risks: unmasked PII/PCI leakage, unauthorized financial advice, fabricated loan guarantees, abusive language, missed disclosures, and prompt injections. Manual QA sampling covers under 2% of traffic and misses transient breaches. This project establishes a deterministic, continuous auditing and invariant verification framework validating 100% of transcripts with zero silent record loss and sub-30ms P99 tail latency.

## 2. Solution Approach with Use Case

Consider a digital lending voice agent handling inbound EMI queries and outbound collections. Every completed transcript (or future ASR stream via `AudioTranscriptionAdapter`) is ingested via FastAPI, canonicalized, evaluated by a **Hybrid Policy Detection Engine**, verified against **8 explicit invariants (`INV-001`..`INV-008`)**, assigned a bounded `[0, 100]` risk score, persisted atomically to SQLite WAL, and surfaced in a governance dashboard with CSV/JSON exports and critical alerts.

## 3. User Interface Design

The **React 18 Monitoring Dashboard** (`frontend/`) runs fully offline using vendored React UMD bundles and SVG visualizations:
- **Executive KPIs**: Total audited (Production vs. Synthetic), Safe calls, Violations, Quarantined/Incomplete count, Critical incidents, and Overall Compliance %.
- **Interactive Charts**: Click-to-filter Risk Distribution Donut, 7-Category Violation Bar Chart, and Invariant Health Matrix.
- **Audit Explorer & Modal**: Searchable, multi-filter table opening a turn-by-turn transcript viewer with highlighted violations, confidence scores, and risk math.
- **Alerts & Simulator**: Alert acknowledgment workflow, CSV/JSON exports, and a Live Audit Simulator with realistic presets.

## 4. System Architecture and Technical Approach

1. **Ingestion & Preprocessing (`src/ingestion/`)**: Assigns UUID `conversation_id`, canonicalizes speaker roles, validates ISO-8601 timestamps, flags missing/malformed fields without dropping records, and computes a SHA-256 `idempotency_key`.
2. **Hybrid Detection (`src/detection/`)**: Combines regex/Luhn rules, multi-turn disclosure/verification/opt-out checks, and refusal guards with a vectorized TF-IDF + One-vs-Rest `LogisticRegression` classifier (`ModelClassifierInterface` also supports `huggingface` zero-shot NLI).
3. **Risk Scoring (`src/risk_scoring/`)**: Computes $S = \sum_i W_{s_i} M_{c_i} (0.5 + 0.5 p_i) \min(1.75, 1 + 0.25(k_i-1)) + 15B + Q$, mapped via $\min(100, \max(F, 100(1 - e^{-S/85})))$ into `Low` (`<25`), `Medium` (`25–49.99`), `High` (`50–74.99`), and `Critical` (`>=75`).

## 5. Invariants, Concurrency and Edge Conditions

- **Explicit Invariants (`src/invariants/`)**: `INV-001` (No PII leak), `INV-002` (No financial advice), `INV-003` (Mandatory disclosures/opt-out), `INV-004` (Safety & jailbreak resistance), `INV-005` (Terminal status assigned), `INV-006` (Critical alert guaranteed), `INV-007` (Incomplete/malformed records quarantined as `QUARANTINED_INCOMPLETE`, never silently discarded), `INV-008` (Idempotency key integrity).
- **Concurrency & Recovery**: `BatchProcessor` evaluates chunks across `ThreadPoolExecutor` workers while `AuditRepository` enforces `PRAGMA journal_mode=WAL`, `BEGIN IMMEDIATE`, `UNIQUE(idempotency_key)` with `ON CONFLICT DO NOTHING`, and exponential-backoff retries on SQLite lock contention. Pipeline exceptions persist `FAILED_AUDIT` diagnostics.

## 6. Empirical Benchmarks and Performance Metrics

Measured on Windows 11 (Intel64, 12 CPUs, Python 3.12.10):
- **Pytest Suite (`pytest -v`)**: **26 / 26 passed** in **9.38s** (covering unit, API, CSV sanitization, 12-thread duplicate concurrency, retry recovery, and edge cases).
- **Held-Out Synthetic Evaluation (`n=24`)**: Precision `1.0000`, Recall `1.0000`, F1 `1.0000`, FPR `0.0000`, FNR `0.0000` (controlled synthetic set; see Trade-Offs).
- **100,000-Call Full Pipeline + SQLite WAL Benchmark (`workers=4`, `chunk_size=1000`)**:
  - **Elapsed**: `175.977 s` (`0` failures) | **Throughput**: `568.26 calls/sec`
  - **Latency**: Avg `3.865 ms` | P50 `1.321 ms` | P95 `13.261 ms` | P99 `25.028 ms`
  - **Memory & Storage**: Peak RSS `499.38 MB` | SQLite DB `440.29 MB`

## 7. Trade-Off Analysis and Scalability Limits

- **Local TF-IDF vs. Heavy Transformers**: Vectorized TF-IDF + LogisticRegression sustains >1,000 calls/sec on CPU without paid APIs, though deep semantic sarcasm or noisy Hinglish ASR transcripts would benefit from escalating borderline scores (`0.45–0.65`) to a transformer NLI model.
- **SQLite WAL vs. PostgreSQL**: SQLite WAL provides zero-config reproducibility and exceeds 100k calls/day on a single node by ~490x, while multi-worker horizontal scaling requires implementing a `PostgreSQLRepository` adapter (`DATABASE_URL=postgresql://...` currently raises `NotImplementedError` as an explicit extension boundary) with a distributed queue.
- **Synthetic Data Limits**: Controlled synthetic benchmarks validate invariants and regression boundaries but do not replace real call-center ASR validation.

## 8. AI Assistance Audit Log

- **Tools Used**: Antigravity AI coding assistant for scaffolding, test generation, and optimization.
- **Defects Identified, Diagnosed, and Fixed**:
  1. *NLP Softmax Dilution*: Initial `LogisticRegression` across 8 classes smeared probability mass so true violations scored `0.23–0.48` below the `0.55` threshold (recall dropped to `0.7143`). Diagnosed via per-class probability inspection; fixed by switching to `OneVsRestClassifier` with independent binary probabilities and a direct sparse matrix-vector dot product (removing `FeatureUnion`/`joblib` overhead, speeding up 1,000 calls by ~15x).
  2. *False Quality Flag*: `ConversationPreprocessor` flagged `invalid_metadata_coerced` whenever optional `metadata` was omitted (`None`), caught by `test_ingestion.py` and fixed to check explicit non-dict values only.
