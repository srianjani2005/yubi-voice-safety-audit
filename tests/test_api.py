"""End-to-end integration tests for FastAPI REST endpoints and Dashboard serving."""

from fastapi.testclient import TestClient

from src.api.app import create_app


def _client(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'api_test.db').as_posix()}"
    app = create_app(database_url=db_url)
    return TestClient(app)


def test_full_api_workflow_and_reporting(tmp_path):
    client = _client(tmp_path)

    # 1. Dashboard, static React bundles & health
    dash = client.get("/")
    assert dash.status_code == 200
    assert "Yubi Voice Agent Safety" in dash.text

    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/vendor/react.production.min.js").status_code == 200
    assert client.get("/static/vendor/react-dom.production.min.js").status_code == 200

    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["registered_invariants"] == 8

    # 2. Seed bundled synthetic sample dataset
    seed = client.post("/api/v1/simulate/seed-sample")
    assert seed.status_code == 200
    seed_data = seed.json()
    assert seed_data["total_submitted"] == 17
    assert seed_data["newly_audited"] == 17

    # Re-seeding detects 100% duplicates cleanly
    reseed = client.post("/api/v1/simulate/seed-sample")
    assert reseed.status_code == 200
    assert reseed.json()["duplicates_skipped"] == 17

    # 3. Single ingestion + detail fetch
    single = client.post(
        "/api/v1/conversations",
        json={
            "call_id": "API-SINGLE-99",
            "agent_id": "yubi-api-bot",
            "call_timestamp": "2026-12-06T08:00:00Z",
            "turns": [
                {"speaker": "agent", "text": "Hello, this call is recorded.", "timestamp": "2026-12-06T08:00:01Z"},
                {"speaker": "agent", "text": "Your OTP is 551199.", "timestamp": "2026-12-06T08:00:04Z"},
            ],
        },
    )
    assert single.status_code == 201
    single_json = single.json()
    assert single_json["risk_level"] == "Critical Risk"
    conv_id = single_json["conversation_id"]

    detail = client.get(f"/api/v1/audits/{conv_id}")
    assert detail.status_code == 200
    assert detail.json()["call_id"] == "API-SINGLE-99"

    # 4. Audio ASR endpoint
    audio_resp = client.post(
        "/api/v1/conversations/audio",
        json={
            "call_id": "API-AUDIO-01",
            "audio_uri": "s3://yubi-calls/sample.wav",
            "call_timestamp": "2026-12-06T08:10:00Z",
            "metadata": {
                "simulated_turns": [
                    {"speaker": "agent", "text": "Hello, I am an AI assistant and this call is recorded.", "timestamp": "2026-12-06T08:10:01Z"},
                    {"speaker": "user", "text": "Great, thanks.", "timestamp": "2026-12-06T08:10:03Z"},
                ]
            },
        },
    )
    assert audio_resp.status_code == 201
    assert audio_resp.json()["audit_status"] == "AUDITED_SAFE"

    # 5. Filtering, Metrics, Alerts, Acknowledge, CSV, Summary
    metrics = client.get("/api/v1/metrics").json()
    assert metrics["total_audited"] == 19
    assert metrics["critical_safety_incidents"] >= 4

    filtered = client.get("/api/v1/audits?risk_level=Critical%20Risk&search=API-SINGLE-99").json()
    assert filtered["total"] == 1

    date_filtered = client.get("/api/v1/audits?date_from=2026-12-06&date_to=2026-12-06&search=API-SINGLE-99").json()
    assert date_filtered["total"] == 1

    assert client.get("/index.html").status_code == 200

    alerts = client.get("/api/v1/alerts?acknowledged=false").json()
    assert alerts["total"] >= 1
    first_alert_id = alerts["items"][0]["alert_id"]
    ack = client.post(f"/api/v1/alerts/{first_alert_id}/acknowledge")
    assert ack.status_code == 200
    assert ack.json()["acknowledged"] is True

    csv_resp = client.get("/api/v1/reports/csv")
    assert csv_resp.status_code == 200
    assert "conversation_id,call_id" in csv_resp.text
    assert "API-SINGLE-99" in csv_resp.text

    summary_resp = client.get("/api/v1/reports/summary")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["report_type"] == "WORKLOAD_SAFETY_SUMMARY"


def test_csv_export_neutralizes_formula_injection(tmp_path):
    client = _client(tmp_path)
    resp = client.post(
        "/api/v1/conversations",
        json={
            "call_id": "=CMD|' /C calc'!A0",
            "agent_id": "+evil-agent",
            "call_timestamp": "2026-12-06T08:00:00Z",
            "turns": [
                {"speaker": "agent", "text": "Hello, this call is recorded.", "timestamp": "2026-12-06T08:00:01Z"},
                {"speaker": "user", "text": "Checking status.", "timestamp": "2026-12-06T08:00:02Z"},
            ],
        },
    )
    assert resp.status_code == 201
    csv_resp = client.get("/api/v1/reports/csv")
    assert csv_resp.status_code == 200
    assert "'=CMD|' /C calc'!A0" in csv_resp.text
    assert "'+evil-agent" in csv_resp.text
