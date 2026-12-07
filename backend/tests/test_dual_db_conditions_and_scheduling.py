"""
Tests for:
1. Condition semantic-tag stripping and category classification
2. Read-only enforcement on carepilot_v3 (ehr_db)
3. Dual-DB separation (/health, /api/patient/{id}/ehr, /api/notifications/doctor/alerts)
4. AI next-available-date suggestion & patient date counter-proposal + clinician revision
"""
from __future__ import annotations

import datetime
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.app.api.patient import _parse_condition_description
from backend.app.core.auth import create_access_token
from backend.app.db.models_v3 import Appointment, Consultation, Patient
from backend.app.db.session import SessionLocal, EhrSessionLocal
from backend.app.main import app


def test_parse_condition_description_strips_tags():
    assert _parse_condition_description("Hypertension (disorder)") == ("Hypertension", "disorder")
    assert _parse_condition_description("Medication review due (situation)") == ("Medication review due", "situation")
    assert _parse_condition_description("Fever (finding)") == ("Fever", "finding")
    assert _parse_condition_description("Cyst (morphologic abnormality)") == ("Cyst", "other")
    assert _parse_condition_description("General checkup") == ("General checkup", "other")
    assert _parse_condition_description(None) == ("Description unavailable", "other")


def test_ehr_db_session_is_strictly_read_only():
    ehr = EhrSessionLocal()
    try:
        ro = ehr.execute(text("SHOW transaction_read_only")).scalar()
        assert str(ro).lower() in ("on", "true")
        with pytest.raises(DBAPIError):
            ehr.execute(text("UPDATE patients SET first_name = first_name WHERE 1=0"))
        ehr.rollback()
    finally:
        ehr.close()


def test_ehr_conditions_categories_and_dual_db_health_and_scheduling():
    ehr = EhrSessionLocal()
    db = SessionLocal()
    created_cid = None
    try:
        patient = ehr.query(Patient).first()
        assert patient is not None
        doc_token = create_access_token(1001)
        doc_headers = {"Authorization": f"Bearer {doc_token}"}

        # Look up the patient's user account in carepilot_consultations if seeded,
        # or test via clinician + existing patient user 1002.
        row = db.execute(
            text("SELECT id, patient_id FROM users WHERE role = 'patient' AND patient_id IS NOT NULL ORDER BY id ASC LIMIT 1")
        ).first()
        assert row is not None
        pat_user_id, pat_pid = int(row[0]), str(row[1])
        pat_headers = {"Authorization": f"Bearer {create_access_token(pat_user_id)}"}

        client = TestClient(app)

        # 1. Dual-DB health check
        health = client.get("/health")
        assert health.status_code == 200
        hdata = health.json()
        assert hdata["consultations_db_connected"] is True
        assert hdata["ehr_db_connected"] is True
        assert hdata["server_time"].endswith("Z")

        # 2. Categorized active/past EHR conditions with no bracketed tags
        ehr_resp = client.get(f"/api/patient/{pat_pid}/ehr", headers=doc_headers)
        assert ehr_resp.status_code == 200, ehr_resp.text
        edata = ehr_resp.json()
        assert "conditionCounts" in edata
        for cond in edata["conditions"]:
            assert cond["category"] in ("disorder", "finding", "situation", "other")
            assert not cond["description"].endswith("(disorder)")
            assert not cond["description"].endswith("(finding)")
            assert not cond["description"].endswith("(situation)")

        # 3. Doctor priority alerts work without cross-DB SQL join
        alerts_resp = client.get("/api/notifications/doctor/alerts", headers=doc_headers)
        assert alerts_resp.status_code == 200

        # 4. Seed an approved consultation in carepilot_consultations & verify AI + patient + clinician flow
        created_cid = f"test-sched-{uuid.uuid4().hex[:12]}"
        db.add(
            Consultation(
                id=created_cid,
                patient_id=pat_pid,
                query_text="Schedule follow-up check",
                validation_status="passed",
                thread_status="delivered",
                doctor_action="approved",
                is_red_flag_override=False,
                urgency_final="routine",
                is_eval=True,
            )
        )
        db.commit()

        sugg_resp = client.get(
            f"/api/consult/{created_cid}/appointment-suggestion",
            headers=doc_headers,
        )
        assert sugg_resp.status_code == 200, sugg_resp.text
        sugg = sugg_resp.json()
        sugg_dt = datetime.datetime.fromisoformat(sugg["suggested_start_at"].replace("Z", "+00:00"))
        assert sugg_dt > datetime.datetime.now(datetime.timezone.utc)
        assert sugg_dt.astimezone().weekday() < 5

        rec_resp = client.post(
            f"/api/consult/{created_cid}/appointment-recommendation",
            headers=doc_headers,
            json={
                "proposed_start_at": sugg["suggested_start_at"],
                "ai_suggested_start_at": sugg["suggested_start_at"],
                "follow_up_window": sugg["follow_up_window"],
                "recommendation_note": "Routine follow-up",
            },
        )
        assert rec_resp.status_code == 201, rec_resp.text
        appt_id = rec_resp.json()["appointment_id"]

        alt_dt = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=10)).replace(microsecond=0)
        pat_sugg = client.post(
            f"/api/appointments/{appt_id}/suggest-date",
            headers=pat_headers,
            json={
                "suggested_start_at": alt_dt.isoformat(),
                "response_note": "Afternoon works better for me",
            },
        )
        assert pat_sugg.status_code == 200, pat_sugg.text
        assert pat_sugg.json()["status"] == "recommended"
        assert pat_sugg.json()["patient_suggested_start_at"] is not None

        rev_resp = client.post(
            f"/api/appointments/{appt_id}/revise",
            headers=doc_headers,
            json={"accept_patient_suggestion": True},
        )
        assert rev_resp.status_code == 200, rev_resp.text
        assert rev_resp.json()["status"] == "patient_confirmed"
        assert rev_resp.json()["patient_suggested_start_at"] is None
    finally:
        if created_cid:
            db.query(Appointment).filter(Appointment.consultation_id == created_cid).delete()
            db.query(Consultation).filter(Consultation.id == created_cid).delete()
            db.commit()
        db.close()
        ehr.close()
