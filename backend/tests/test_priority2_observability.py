"""
Tests for Priority 2:
  - PHI/PII scrubbing across log records and structured payloads
  - Prometheus /metrics endpoint exposing LLM latency, NLI rates, red-flag hits, and queue depth
  - OpenTelemetry tracer/span creation without PHI attributes
"""
from __future__ import annotations

import logging

from fastapi.testclient import TestClient

from backend.app.core.phi_logging import PhiScrubbingFilter, scrub_phi_text, scrub_phi_value
from backend.app.core.telemetry import (
    record_llm_latency,
    record_pipeline_outcome,
    record_redflag,
    start_span,
)
from backend.app.main import app


def test_phi_scrubbing_masks_emails_ssn_phones_tokens_and_keys():
    raw = (
        "Patient jane.doe@example.org (SSN 123-45-6789, phone 415-555-0192) "
        "sent query_text=my_secret_symptom with Authorization=Bearer abc.def.ghi"
    )
    cleaned = scrub_phi_text(raw)
    assert "jane.doe@example.org" not in cleaned
    assert "123-45-6789" not in cleaned
    assert "415-555-0192" not in cleaned
    assert "my_secret_symptom" not in cleaned
    assert "abc.def.ghi" not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned
    assert "[REDACTED_SSN]" in cleaned
    assert "[REDACTED_PHONE]" in cleaned
    assert "[REDACTED_TOKEN]" in cleaned

    nested = scrub_phi_value(
        {
            "consultation_id": "c-123",
            "patient_name": "Jane Doe",
            "query_text": "My A1c is 8.2",
            "nested": [{"email": "a@b.com", "status": "ok"}],
        }
    )
    assert nested["consultation_id"] == "c-123"
    assert nested["patient_name"] == "[REDACTED]"
    assert nested["query_text"] == "[REDACTED]"
    assert nested["nested"][0]["email"] == "[REDACTED]"
    assert nested["nested"][0]["status"] == "ok"


def test_logging_filter_scrubs_formatted_args_in_place():
    flt = PhiScrubbingFilter()
    record = logging.LogRecord(
        name="carepilot.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Processing request for %s phone=%s",
        args=("alice@hospital.org", "555-234-5678"),
        exc_info=None,
    )
    assert flt.filter(record) is True
    rendered = record.getMessage()
    assert "alice@hospital.org" not in rendered
    assert "555-234-5678" not in rendered
    assert "[REDACTED_EMAIL]" in rendered
    assert "[REDACTED_PHONE]" in rendered


def test_prometheus_metrics_and_otel_spans():
    record_redflag("firm")
    record_llm_latency("qwen3:8b", "full", 1250)
    record_pipeline_outcome(
        ablation_arm="full",
        validation_status="passed_with_warning",
        is_red_flag_override=False,
    )
    with start_span("carepilot.test_span", {"ablation_arm": "full"}):
        pass

    client = TestClient(app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    body = resp.text
    assert "carepilot_llm_latency_seconds" in body
    assert "carepilot_nli_validation_total" in body
    assert "carepilot_redflag_hits_total" in body
    assert "carepilot_worker_queue_depth" in body
    assert "carepilot_http_requests_total" in body


def test_security_hardening_ws_tickets_pbkdf2_metrics_guard_and_proxy_ip(monkeypatch):
    from types import SimpleNamespace
    from starlette.websockets import WebSocketDisconnect
    from backend.app.core.auth import create_access_token, hash_password, verify_password
    from backend.app.core.rate_limit import extract_client_ip
    from backend.app.core.settings import settings

    # 1. OWASP 600k-iteration PBKDF2 hashing + backward compatibility
    hashed = hash_password("StrongClinicianPass!2026")
    assert hashed.startswith("pbkdf2:sha256:600000$")
    assert verify_password("StrongClinicianPass!2026", hashed) is True
    assert verify_password("WrongPassword", hashed) is False

    # 2. Trusted proxy IP extraction
    req = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers={"x-forwarded-for": "203.0.113.45, 10.0.0.1"},
    )
    assert extract_client_ip(req) == "203.0.113.45"
    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.99"),
        headers={"x-forwarded-for": "203.0.113.45"},
    )
    assert extract_client_ip(untrusted_req) == "198.51.100.99"

    # 3. Optional /metrics bearer guard
    client = TestClient(app)
    monkeypatch.setattr(settings, "metrics_auth_token", "prom-scrape-secret")
    assert client.get("/metrics").status_code == 401
    ok_metrics = client.get("/metrics", headers={"Authorization": "Bearer prom-scrape-secret"})
    assert ok_metrics.status_code == 200
    monkeypatch.setattr(settings, "metrics_auth_token", "")

    # 4. Single-use WebSocket ticket issuance & replay rejection
    doc_tok = create_access_token(1001)
    ticket_resp = client.post("/ws/queue/ticket", headers={"Authorization": f"Bearer {doc_tok}"})
    assert ticket_resp.status_code == 200
    ticket = ticket_resp.json()["ticket"]
    with client.websocket_connect(f"/ws/queue?ticket={ticket}") as ws:
        snap = ws.receive_text()
        assert "queue_snapshot" in snap

    # Replaying the consumed ticket must fail (1008 policy close)
    try:
        with client.websocket_connect(f"/ws/queue?ticket={ticket}") as ws:
            ws.receive_text()
        assert False, "Consumed WS ticket should not be reusable"
    except WebSocketDisconnect as exc:
        assert exc.code == 1008

    # Raw ?token=... in production is rejected
    monkeypatch.setattr(settings, "app_env", "production")
    try:
        with client.websocket_connect(f"/ws/queue?token={doc_tok}") as ws:
            ws.receive_text()
        assert False, "Raw query token should be rejected in production"
    except WebSocketDisconnect as exc:
        assert exc.code == 1008
