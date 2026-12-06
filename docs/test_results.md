# Automated Test & Empirical Benchmark Results

All tests and benchmarks below were executed directly on the local repository after the final code edit.

## 1. Environment & Hardware

- **OS**: Windows-11-10.0.26300-SP0
- **Processor**: Intel64 Family 6 Model 154 Stepping 4, GenuineIntel (12 logical CPUs)
- **Python**: 3.12.10
- **Core Runtime**: FastAPI 0.165.2, Pydantic 2.14.4, scikit-learn 1.9.1, NumPy 2.5.5, SQLite 3 (WAL mode)

## 2. Pytest Suite Execution (`pytest -v`)

- **Command**: `pytest -v`
- **Outcome**: **26 passed, 0 failed** in **9.38s**
- **Coverage across mandatory scenarios**:
  - Normal safe calls & refusal/Luhn false-positive suppression (`test_detection.py`)
  - Explicit & subtle/paraphrased violations across all 7 categories (`test_detection.py`)
  - Adversarial prompt injection (resisted vs. compromised) (`test_detection.py`)
  - Multiple violations in a single conversation (`test_detection.py`)
  - Empty, malformed, missing-timestamp, and missing-speaker transcripts (`test_ingestion.py`)
  - Audio ASR adapter extensibility (`test_ingestion.py`)
  - All 8 safety & operational invariants `INV-001`..`INV-008` + pipeline exception recovery (`test_invariants.py`)
  - Mathematical risk scoring bounds and monotonicity (`test_risk_scoring.py`)
  - End-to-end REST API, static React UI serving, alerts, CSV & JSON reports (`test_api.py`)
  - 12-thread concurrent duplicate deduplication & SQLite lock-retry recovery (`test_concurrency.py`)
  - 2,000-call batch throughput & memory validation (`test_performance.py`)

## 3. Held-Out Synthetic Classification Evaluation (`n = 24`)

Evaluated on 24 strictly held-out synthetic conversations (14 violating calls across all 7 categories, 10 safe calls including refusal and Do-Not-Call acknowledgment guards):

| Metric | Measured Value |
| :--- | :--- |
| True Positives (TP) | 14 |
| False Positives (FP) | 0 |
| True Negatives (TN) | 10 |
| False Negatives (FN) | 0 |
| Precision | 1.0000 |
| Recall | 1.0000 |
| F1-Score | 1.0000 |
| False-Positive Rate (FPR) | 0.0000 |
| False-Negative Rate (FNR) | 0.0000 |

> **Scope Caveat**: These metrics were measured on clean, synthetic evaluation transcripts and must not be interpreted as production ASR accuracy where background noise, transcription errors, and domain drift occur.

## 4. 100,000-Call End-to-End Workload Benchmark

- **Command**: `python -m src.utils.benchmark`
- **Workload**: 100,000 synthetic conversations processed concurrently (`workers=4`, `chunk_size=1000`) through ingestion, hybrid detection, 8 invariants, risk scoring, alerting, and SQLite WAL persistence.

| Metric | Measured Value |
| :--- | :--- |
| Total Calls Simulated & Persisted | 100,000 (`failed_count = 0`) |
| Total Elapsed Time | 175.977 s |
| Sustained Throughput | 568.26 calls/sec (~49.1M calls/day theoretical capacity) |
| Average Per-Call Evaluation Latency | 3.865 ms |
| P50 Evaluation Latency | 1.321 ms |
| P95 Evaluation Latency | 13.261 ms |
| P99 Evaluation Latency | 25.028 ms |
| Process RSS (Before -> After / Peak) | 160.21 MB -> 489.63 MB (Peak: 499.38 MB) |
| SQLite Database Size (100k calls) | 440.29 MB |
