"""Item 5 tests: PatientResponseRequest cleanup, SEC-08 API CSP headers, and DDL_STATEMENTS removal."""
from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from backend.app.api.appointments import PatientResponseRequest
from backend.app.core.auth import create_access_token
from backend.app.db.models_v3 import Patient, User
from backend.app.db.session import EhrSessionLocal, SessionLocal
from backend.app.main import app


def test_item5a_patient_response_request_schema_and_422_on_suggest():
    # Schema & docs must no longer advertise 'suggest' or suggested_start_at
    assert "suggested_start_at" not in PatientResponseRequest.model_fields
    doc_str = (PatientResponseRequest.__doc__ or "").lower()
    resp_desc = (PatientResponseRequest.model_fields["response"].description or "").lower()
    assert "suggest" not in doc_str
    assert "suggest" not in resp_desc

    db = SessionLocal()
    ehr = EhrSessionLocal()
    pat_uid = 99105
    try:
        patient = ehr.query(Patient).first()
        assert patient is not None

        db.query(User).filter(User.id == pat_uid).delete()
        db.commit()
        db.add(
            User(
                id=pat_uid,
                username=f"item5_pat_{uuid.uuid4().hex[:6]}",
                email=f"item5-{uuid.uuid4().hex[:6]}@carepilot.local",
                full_name="Item5 Patient",
                role="patient",
                patient_id=patient.id,
                is_active=True,
                token_version=1,
            )
        )
        db.commit()

        token = create_access_token(pat_uid)
        client = TestClient(app)
        resp = client.post(
            "/api/appointments/nonexistent-appt-id/response",
            headers={"Authorization": f"Bearer {token}"},
            json={"response": "suggest"},
        )
        assert resp.status_code == 422
    finally:
        db.query(User).filter(User.id == pat_uid).delete()
        db.commit()
        db.close()
        ehr.close()


def test_item5b_sec08_api_csp_header_and_docs_exempt():
    client = TestClient(app)

    # /api/* responses must carry baseline restrictive API CSP + existing security headers
    api_resp = client.get("/api/auth/config")
    assert api_resp.status_code == 200
    assert api_resp.headers.get("content-security-policy") == "default-src 'none'; frame-ancestors 'none'"
    assert api_resp.headers.get("x-content-type-options") == "nosniff"
    assert api_resp.headers.get("x-frame-options") == "DENY"
    assert api_resp.headers.get("cache-control") == "no-store"

    # /docs, /redoc, /openapi.json must remain exempt and operational
    for path in ("/docs", "/redoc", "/openapi.json"):
        doc_resp = client.get(path)
        assert doc_resp.status_code == 200
        assert "default-src 'none'" not in (doc_resp.headers.get("content-security-policy") or "")


def test_item5c_init_consultations_db_has_no_unused_ddl_statements():
    from backend.scripts import init_consultations_db

    assert not hasattr(init_consultations_db, "DDL_STATEMENTS")
    assert callable(init_consultations_db._run_alembic_migrations)
    assert callable(init_consultations_db.main)
