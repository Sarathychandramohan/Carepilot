"""
Tests for Priority 0.2 Background Worker Queue (B2->B5 offload + WebSocket push).
"""
from __future__ import annotations

import asyncio
import datetime
import json
import uuid

from fastapi.testclient import TestClient

from backend.app.core.auth import create_access_token
from backend.app.core.job_queue import (
    process_pipeline_job,
    publish_queue_event,
    register_ws_subscriber,
    unregister_ws_subscriber,
)
from backend.app.core.settings import settings
from backend.app.db.models_v3 import Consultation, ConsultationReply, Patient, User
from backend.app.db.session import EhrSessionLocal, SessionLocal
from backend.app.main import app


def test_async_consultation_dispatch_worker_completion_and_ws_event(monkeypatch):
    db = SessionLocal()
    ehr = EhrSessionLocal()
    created_cid = None
    pat_uid = 99011
    doc_uid = 1001
    dispatched_jobs: list[dict] = []

    try:
        patient = ehr.query(Patient).first()
        assert patient is not None

        db.add(
            User(
                id=pat_uid,
                username=f"async_pat_{uuid.uuid4().hex[:6]}",
                email=f"async-pat-{uuid.uuid4().hex[:8]}@carepilot.local",
                full_name="Async Test Patient",
                role="patient",
                patient_id=patient.id,
                is_active=True,
            )
        )
        db.commit()

        monkeypatch.setattr(settings, "pipeline_execution_mode", "async")
        monkeypatch.setattr(settings, "redis_url", "")
        monkeypatch.setattr(
            "backend.app.api.consult.enqueue_pipeline_job",
            lambda job: dispatched_jobs.append(job) or "mock_queue",
        )
        monkeypatch.setattr(
            "backend.app.main.enqueue_pipeline_job",
            lambda job: dispatched_jobs.append(job) or "mock_queue",
        )

        client = TestClient(app)
        pat_headers = {"Authorization": f"Bearer {create_access_token(pat_uid)}"}
        doc_headers = {"Authorization": f"Bearer {create_access_token(doc_uid)}"}

        # 1. Non-red-flag query returns fast with thread_status='processing'
        resp = client.post(
            "/api/consult",
            headers=pat_headers,
            json={
                "patient_id": patient.id,
                "query_text": "What was my recent cholesterol reading?",
                "ablation_config": "full",
                "edit_memory": False,
                "is_eval": False,
            },
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()
        created_cid = data["consultation_id"]
        assert data["thread_status"] == "processing"
        assert data["validation_status"] == "pending"
        assert data["has_draft"] is False
        assert len(dispatched_jobs) == 1
        assert dispatched_jobs[0]["job_type"] == "initial"
        assert dispatched_jobs[0]["consultation_id"] == created_cid

        # 2. Status endpoint exposes is_processing without leaking drafts
        st = client.get(f"/api/consult/{created_cid}/status", headers=pat_headers)
        assert st.status_code == 200
        assert st.json()["is_processing"] is True
        assert st.json()["has_draft"] is False

        # 3. Clinician queue includes 'processing' consultations
        q_resp = client.get("/api/queue?status=awaiting_doctor", headers=doc_headers)
        assert q_resp.status_code == 200
        assert any(row["id"] == created_cid and row["thread_status"] == "processing" for row in q_resp.json())

        # 4. Worker executes B2->B5 asynchronously & broadcasts WebSocket event
        def _fake_stages(consultation, *, db, **kwargs):
            consultation.intent = "lab_result_query"
            consultation.urgency_final = "routine"
            consultation.ai_draft_json = {"sentences": [{"text": "LDL looks stable.", "citations": []}]}
            consultation.validation_status = "passed"
            consultation.thread_status = "awaiting_doctor"
            consultation.updated_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            db.add(consultation)
            db.commit()
            db.refresh(consultation)
            return consultation

        monkeypatch.setattr("backend.app.pipeline.orchestrator._run_clinical_stages", _fake_stages)

        async def _check_ws_broadcast():
            loop = asyncio.get_running_loop()
            q: asyncio.Queue = asyncio.Queue()
            register_ws_subscriber(loop, q)
            try:
                status = await asyncio.to_thread(process_pipeline_job, dispatched_jobs[0])
                assert status == "passed"
                raw_msg = await asyncio.wait_for(q.get(), timeout=2.0)
                parsed = json.loads(raw_msg)
                assert parsed["type"] == "consultation_updated"
                assert parsed["consultation_id"] == created_cid
                assert parsed["thread_status"] == "awaiting_doctor"
                assert parsed["has_draft"] is True
            finally:
                unregister_ws_subscriber(loop, q)

        asyncio.run(_check_ws_broadcast())

        # 5. Follow-up reply also enqueues async job cleanly
        rep = client.post(
            "/api/conversations/reply",
            headers=pat_headers,
            params={"conversation_id": created_cid, "query_text": "Should I repeat it next month?"},
        )
        assert rep.status_code == 200, rep.text
        assert rep.json()["threadStatus"] == "processing"
        assert len(dispatched_jobs) == 2
        assert dispatched_jobs[1]["job_type"] == "followup"

        # 6. Worker unexpected error gracefully transitions to manual_required (never stuck)
        def _boom(*args, **kwargs):
            raise RuntimeError("simulated ollama crash")

        monkeypatch.setattr("backend.app.pipeline.orchestrator._run_clinical_stages", _boom)
        fallback_status = process_pipeline_job(dispatched_jobs[1])
        assert fallback_status == "manual_required"
        st2 = client.get(f"/api/consult/{created_cid}/status", headers=doc_headers)
        assert st2.json()["thread_status"] == "awaiting_doctor"
        assert st2.json()["validation_status"] == "manual_required"

        # 7. Firm red-flag queries still fail closed immediately without entering worker queue
        before_jobs = len(dispatched_jobs)
        rf_resp = client.post(
            "/api/consult",
            headers=pat_headers,
            json={
                "patient_id": patient.id,
                "query_text": "I have severe crushing chest pain and trouble breathing right now",
                "ablation_config": "full",
                "edit_memory": False,
                "is_eval": False,
            },
        )
        assert rf_resp.status_code == 201, rf_resp.text
        rf_data = rf_resp.json()
        assert rf_data["is_red_flag_override"] is True
        assert rf_data["thread_status"] == "awaiting_doctor"
        assert rf_data["urgency_final"] == "urgent"
        assert len(dispatched_jobs) == before_jobs

        # Clean up red flag row too
        db.query(Consultation).filter(Consultation.id == rf_data["consultation_id"]).delete()
        db.commit()
    finally:
        if created_cid:
            db.query(ConsultationReply).filter(ConsultationReply.consultation_id == created_cid).delete()
            db.query(Consultation).filter(Consultation.id == created_cid).delete()
        db.query(User).filter(User.id == pat_uid).delete()
        db.commit()
        db.close()
        ehr.close()


def test_websocket_receives_published_event():
    client = TestClient(app)
    doc_tok = create_access_token(1001)
    with client.websocket_connect(f"/ws/queue?token={doc_tok}") as ws:
        initial = json.loads(ws.receive_text())
        assert initial["type"] == "queue_snapshot"
        publish_queue_event({"type": "consultation_updated", "consultation_id": "test-ws-1"})
        pushed = json.loads(ws.receive_text())
        assert pushed["type"] == "consultation_updated"
        assert pushed["consultation_id"] == "test-ws-1"
