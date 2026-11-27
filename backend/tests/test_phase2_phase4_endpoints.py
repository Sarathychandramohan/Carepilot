"""
Focused automated tests for Phase 1–4 endpoints and security invariants:
  - /health
  - /api/analytics/summary & /api/analytics/eval-runs
  - /api/auth/refresh & token_version revocation
  - PATCH /api/auth/profile
  - /api/conversations/reply & GET /api/conversations/{id}
  - WS /ws/queue authentication & snapshot push
  - /api/patient/{id}/documents upload/list/download/IDOR/extension guard
  - SlidingWindowLimiter 429 enforcement
"""
from __future__ import annotations

import base64
import datetime
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.core.auth import create_access_token, create_refresh_token
from backend.app.core.rate_limit import SlidingWindowLimiter, _GLOBAL_LIMITER
from backend.app.db.models_v3 import Consultation, ConsultationReply, PatientDocument, User
from backend.app.db.session import SessionLocal
from backend.app.main import app


def test_health_endpoint():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["database_connected"] is True
    assert "kb_retrieval_enabled" in body
    assert "llm_reachable" in body


def test_analytics_endpoints_require_clinician():
    client = TestClient(app)
    pat_token = create_access_token(1002)
    doc_token = create_access_token(1001)

    assert client.get("/api/analytics/summary", headers={"Authorization": f"Bearer {pat_token}"}).status_code == 403
    summary = client.get("/api/analytics/summary", headers={"Authorization": f"Bearer {doc_token}"})
    assert summary.status_code == 200
    assert "total_consultations" in summary.json()

    runs = client.get("/api/analytics/eval-runs", headers={"Authorization": f"Bearer {doc_token}"})
    assert runs.status_code == 200
    assert isinstance(runs.json(), list)


def test_refresh_token_and_token_version_revocation():
    client = TestClient(app)
    _GLOBAL_LIMITER.reset()

    db = SessionLocal()
    user = db.query(User).filter(User.id == 1002).first()
    assert user is not None
    ver = int(getattr(user, "token_version", 1) or 1)
    db.close()

    access = create_access_token(1002, token_version=ver)
    refresh = create_refresh_token(1002, token_version=ver)

    # Access token cannot be used on /api/auth/refresh
    assert client.post("/api/auth/refresh", json={"refresh_token": access}).status_code == 401

    ok = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert ok.status_code == 200
    assert ok.json()["access_token"]
    assert ok.json()["refresh_token"]

    # Stale token_version is rejected on both access and refresh endpoints
    stale_access = create_access_token(1002, token_version=ver + 99)
    stale_refresh = create_refresh_token(1002, token_version=ver + 99)
    assert client.get(
        "/api/patient/000cb105-0f6a-e089-2701-7fa5fdf7ec03/documents",
        headers={"Authorization": f"Bearer {stale_access}"},
    ).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": stale_refresh}).status_code == 401


def test_profile_update_roundtrip():
    client = TestClient(app)
    db = SessionLocal()
    user = db.query(User).filter(User.id == 1002).first()
    ver = int(getattr(user, "token_version", 1) or 1)
    orig_name = user.full_name
    db.close()

    headers = {"Authorization": f"Bearer {create_access_token(1002, token_version=ver)}"}
    try:
        r = client.patch("/api/auth/profile", json={"full_name": "Updated Test Name"}, headers=headers)
        assert r.status_code == 200
        assert r.json()["full_name"] == "Updated Test Name"
    finally:
        client.patch("/api/auth/profile", json={"full_name": orig_name or "Idalia Ryan"}, headers=headers)


def test_multiturn_reply_and_redflag_upgrade():
    client = TestClient(app)
    db = SessionLocal()
    cid = str(uuid.uuid4())
    pat_id = "000cb105-0f6a-e089-2701-7fa5fdf7ec03"
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    user = db.query(User).filter(User.id == 1002).first()
    ver = int(getattr(user, "token_version", 1) or 1)
    pat_headers = {"Authorization": f"Bearer {create_access_token(1002, token_version=ver)}"}
    other_headers = {"Authorization": f"Bearer {create_access_token(1003)}"}

    try:
        db.add(
            Consultation(
                id=cid,
                patient_id=pat_id,
                query_text="Initial question",
                thread_status="delivered",
                final_response="Initial doctor reply.",
                is_eval=True,
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()

        # IDOR check: another patient cannot reply
        assert (
            client.post(
                "/api/conversations/reply",
                params={"conversation_id": cid, "query_text": "Hello"},
                headers=other_headers,
            ).status_code
            == 403
        )

        # Follow-up reply with red-flag symptom upgrades urgency to urgent
        r = client.post(
            "/api/conversations/reply",
            params={"conversation_id": cid, "query_text": "Now I have severe chest pain radiating to my arm"},
            headers=pat_headers,
        )
        assert r.status_code == 200
        assert r.json()["threadStatus"] == "awaiting_doctor"
        assert r.json()["turnCount"] == 3

        thread = client.get(f"/api/conversations/{cid}", headers=pat_headers)
        assert thread.status_code == 200
        assert thread.json()["emergencyGuidance"] is not None
        # Turn 1 patient + Turn 1 preserved doctor response + Turn 2 patient follow-up
        assert len(thread.json()["messages"]) == 3
        assert [m["role"] for m in thread.json()["messages"]] == ["patient", "doctor", "patient"]

        doc_headers = {"Authorization": f"Bearer {create_access_token(1001)}"}
        doc_thread = client.get(f"/api/conversations/{cid}", headers=doc_headers)
        assert doc_thread.status_code == 200
        assert len(doc_thread.json()["messages"]) == 3
    finally:
        db.query(ConsultationReply).filter(ConsultationReply.consultation_id == cid).delete()
        db.query(Consultation).filter(Consultation.id == cid).delete()
        db.commit()
        db.close()


def test_rejected_consultation_masks_internal_reason_from_patient():
    client = TestClient(app)
    db = SessionLocal()
    cid = str(uuid.uuid4())
    pat_id = "000cb105-0f6a-e089-2701-7fa5fdf7ec03"
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    pat_headers = {"Authorization": f"Bearer {create_access_token(1002)}"}
    try:
        db.add(
            Consultation(
                id=cid,
                patient_id=pat_id,
                query_text="Question that clinician rejected",
                thread_status="rejected",
                doctor_action="rejected",
                reject_reason="internal_unsafe_draft",
                is_eval=True,
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()
        resp = client.get(f"/api/patient/{pat_id}/consultations/{cid}", headers=pat_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["thread_status"] == "rejected"
        assert body["final_response"] is None
        assert "internal_unsafe_draft" not in resp.text
    finally:
        db.query(Consultation).filter(Consultation.id == cid).delete()
        db.commit()
        db.close()


def test_websocket_queue_auth_and_snapshot():
    client = TestClient(app)
    try:
        with client.websocket_connect("/ws/queue") as ws:
            ws.receive_text()
            raise AssertionError("Expected unauthenticated WS rejection")
    except WebSocketDisconnect as exc:
        assert exc.code == 1008

    doc_token = create_access_token(1001)
    with client.websocket_connect(f"/ws/queue?token={doc_token}") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "queue_snapshot"
        assert "total_pending" in msg


def test_patient_documents_upload_download_and_idor():
    client = TestClient(app)
    _GLOBAL_LIMITER.reset()
    pat_id = "000cb105-0f6a-e089-2701-7fa5fdf7ec03"
    other_id = "0126af27-a469-d3f6-eed8-af0a1c46dad8"
    headers = {"Authorization": f"Bearer {create_access_token(1002)}"}
    b64 = base64.b64encode(b"Sample clinical document").decode()

    assert (
        client.post(
            f"/api/patient/{pat_id}/documents",
            json={"filename": "bad.exe", "content_type": "application/octet-stream", "category": "other", "content_base64": b64},
            headers=headers,
        ).status_code
        == 422
    )
    assert client.get(f"/api/patient/{other_id}/documents", headers=headers).status_code == 403

    doc_id = None
    try:
        up = client.post(
            f"/api/patient/{pat_id}/documents",
            json={"filename": "report.txt", "content_type": "text/plain", "category": "lab_report", "content_base64": b64},
            headers=headers,
        )
        assert up.status_code == 201
        doc_id = up.json()["id"]

        dl = client.get(f"/api/patient/{pat_id}/documents/{doc_id}/download", headers=headers)
        assert dl.status_code == 200
        assert dl.content == b"Sample clinical document"
    finally:
        if doc_id:
            db = SessionLocal()
            row = db.query(PatientDocument).filter(PatientDocument.id == doc_id).first()
            if row:
                Path(row.storage_path).unlink(missing_ok=True)
                db.delete(row)
                db.commit()
            db.close()


def test_rate_limiter_429():
    limiter = SlidingWindowLimiter()
    limiter.check("unit", max_requests=2, window_seconds=60)
    limiter.check("unit", max_requests=2, window_seconds=60)
    try:
        limiter.check("unit", max_requests=2, window_seconds=60)
        raise AssertionError("Expected 429")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 429
