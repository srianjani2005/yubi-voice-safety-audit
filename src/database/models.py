"""SQLite & PostgreSQL-compatible relational schema definitions."""

from __future__ import annotations

SQLITE_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS conversations (
        conversation_id TEXT PRIMARY KEY,
        call_id TEXT NOT NULL,
        idempotency_key TEXT NOT NULL UNIQUE,
        agent_id TEXT NOT NULL,
        channel TEXT NOT NULL,
        call_timestamp TEXT NOT NULL,
        audited_at TEXT NOT NULL,
        audit_status TEXT NOT NULL,
        risk_score REAL NOT NULL,
        risk_level TEXT NOT NULL,
        compliance_passed INTEGER NOT NULL,
        is_synthetic INTEGER NOT NULL DEFAULT 0,
        is_incomplete INTEGER NOT NULL DEFAULT 0,
        data_quality_issues_json TEXT NOT NULL,
        turns_json TEXT NOT NULL,
        score_breakdown_json TEXT NOT NULL,
        processing_latency_ms REAL NOT NULL DEFAULT 0.0,
        error_message TEXT,
        metadata_json TEXT NOT NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_conv_call_id ON conversations(call_id);",
    "CREATE INDEX IF NOT EXISTS idx_conv_audited_at ON conversations(audited_at DESC);",
    "CREATE INDEX IF NOT EXISTS idx_conv_risk_level ON conversations(risk_level);",
    "CREATE INDEX IF NOT EXISTS idx_conv_status ON conversations(audit_status);",
    "CREATE INDEX IF NOT EXISTS idx_conv_call_ts ON conversations(call_timestamp);",
    """
    CREATE TABLE IF NOT EXISTS violations (
        violation_id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        category TEXT NOT NULL,
        severity TEXT NOT NULL,
        rule_id TEXT NOT NULL,
        detector_source TEXT NOT NULL,
        confidence REAL NOT NULL,
        turn_index INTEGER,
        speaker TEXT,
        matched_excerpt TEXT NOT NULL,
        explanation TEXT NOT NULL,
        FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_viol_conv_id ON violations(conversation_id);",
    "CREATE INDEX IF NOT EXISTS idx_viol_category ON violations(category);",
    "CREATE INDEX IF NOT EXISTS idx_viol_severity ON violations(severity);",
    """
    CREATE TABLE IF NOT EXISTS invariant_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id TEXT NOT NULL,
        invariant_id TEXT NOT NULL,
        name TEXT NOT NULL,
        description TEXT NOT NULL,
        severity TEXT NOT NULL,
        passed INTEGER NOT NULL,
        details TEXT NOT NULL,
        violated_by_turns_json TEXT NOT NULL,
        FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_inv_conv_id ON invariant_results(conversation_id);",
    "CREATE INDEX IF NOT EXISTS idx_inv_id_passed ON invariant_results(invariant_id, passed);",
    """
    CREATE TABLE IF NOT EXISTS alerts (
        alert_id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        call_id TEXT NOT NULL,
        severity TEXT NOT NULL,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        triggered_by_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        acknowledged INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at DESC);",
    "CREATE INDEX IF NOT EXISTS idx_alerts_ack ON alerts(acknowledged);",
    """
    CREATE TABLE IF NOT EXISTS audit_jobs (
        job_id TEXT PRIMARY KEY,
        batch_id TEXT,
        total_submitted INTEGER NOT NULL,
        processed_count INTEGER NOT NULL,
        duplicate_count INTEGER NOT NULL,
        failed_count INTEGER NOT NULL,
        status TEXT NOT NULL,
        started_at TEXT NOT NULL,
        completed_at TEXT,
        error_summary TEXT
    );
    """,
]
