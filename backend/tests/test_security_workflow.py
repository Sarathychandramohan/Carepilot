"""Focused non-Chroma security, lifecycle, and truthful-data tests."""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from backend.app.api.auth import LoginRequest, login
from backend.app.api.consult import (
    DoctorReviewRequest,
    deliver_consultation,
    resolve_consultation,
    submit_doctor_review,
)
from backend.app.api.patient import (
    EMERGENCY_PORTAL_GUIDANCE,
    get_patient_consultation,
    get_patient_ehr,
)
from backend.app.core.auth import (
    Principal,
    authorize_patient,
    create_access_token,
    decode_access_token,
    get_current_principal,
    require_clinician,
    verify_password,
)
from backend.app.core.settings import settings
from backend.app.pipeline.normalize import normalize_query_concepts
from backend.app.pipeline.orchestrator import run_pipeline


@pytest.fixture
def auth_settings(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret_key", "test-only-secret-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "auth_token_ttl_minutes", 60)
    monkeypatch.setattr(settings, "auth_token_issuer", "carepilot-test")


def _encoded_password(password: str) -> str:
    salt = "00112233445566778899aabbccddeeff"
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return f"pbkdf2:sha256:100000${salt}${digest}"


def _query_returning(value):
    query = MagicMock()
    query.filter.return_value = query
    query.with_for_update.return_value = query
    query.order_by.return_value = query
    query.offset.return_value = query
    query.limit.return_value = query
    query.first.return_value = value
    query.all.return_value = value if isinstance(value, list) else []
    return query


def test_password_verification_and_invalid_credentials(auth_settings):
    encoded = _encoded_password("correct horse")
    assert verify_password("correct horse", encoded)
    assert not verify_password("wrong", encoded)
    assert not verify_password("correct horse", "malformed")

    db = MagicMock()
    db.query.return_value = _query_returning(None)
    with pytest.raises(HTTPException) as exc:
        login(LoginRequest(identifier="unknown", password="wrong"), db)
    assert exc.value.status_code == 401


def test_signed_token_expiry_and_server_loaded_role(auth_settings):
    issued = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    token = create_access_token(42, now=issued)
    assert decode_access_token(token, now=issued + dt.timedelta(minutes=1)) == 42
    with pytest.raises(HTTPException) as exc:
        decode_access_token(token, now=issued + dt.timedelta(hours=2))
    assert exc.value.status_code == 401

    user = SimpleNamespace(
        id=42, username="patient", role="patient", patient_id="patient-a",
        full_name="Synthetic Patient", is_active=True,
    )
    db = MagicMock()
    db.query.return_value = _query_returning(user)
    current_token = create_access_token(42)
    principal = get_current_principal(
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=current_token), db
    )
    assert principal.role == "patient"
    assert principal.patient_id == "patient-a"


def test_patient_isolation_and_clinician_role():
    patient = Principal(1, "patient", "patient", "patient-a", None)
    authorize_patient(patient, "patient-a")
    with pytest.raises(HTTPException) as exc:
        authorize_patient(patient, "patient-b")
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException):
        require_clinician(patient)

    clinician = Principal(2, "doctor", "doctor", None, "Doctor")
    authorize_patient(clinician, "patient-b")
    assert require_clinician(clinician) == clinician


def test_exact_consultation_resolution_never_uses_alias_fallback():
    db = MagicMock()
    query = _query_returning(None)
    db.query.return_value = query
    assert resolve_consultation(db, "consult-001") is None
    query.order_by.assert_not_called()
    query.limit.assert_not_called()


def test_review_requires_pending_state_and_delivery_is_idempotent():
    clinician = Principal(2, "doctor", "doctor", None, "Doctor")
    row = MagicMock()
    row.thread_status = "approved"
    row.doctor_action = "approved"
    db = MagicMock()
    db.query.return_value = _query_returning(row)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(submit_doctor_review("c1", DoctorReviewRequest(doctor_action="approved"), db, clinician))
    assert exc.value.status_code == 409
    db.rollback.assert_called()

    delivered_at = dt.datetime(2026, 1, 1)
    row.id = "c1"
    row.patient_id = "patient-a"
    row.thread_status = "delivered"
    row.final_response = "Already available in the patient portal."
    row.delivered_at = delivered_at
    result = asyncio.run(deliver_consultation("c1", db, clinician))
    assert result.thread_status == "delivered"
    assert result.delivered_at == str(delivered_at)
    db.commit.assert_not_called()


def test_serialized_repeated_review_and_delivery_only_transition_once():
    """A shared locked row models two requests serialized by SELECT FOR UPDATE."""
    clinician = Principal(2, "doctor", "doctor", None, "Doctor")
    row = SimpleNamespace(
        id="c1", patient_id="patient-a", thread_status="awaiting_doctor",
        doctor_action=None, ai_draft_json={"sentences": [{"text": "Draft response."}]},
        reject_reason=None, final_response=None, edit_categories_json=None,
        consultation_edit_weight=None, doctor_review_seconds=None,
        doctor_reviewed_at=None, edit_distance_chars=None, edit_distance_words=None,
        edr_char=None, edr_word=None, delivered_at=None, patient_notified_at=None,
    )
    db = MagicMock()
    query = _query_returning(row)
    db.query.return_value = query

    first = asyncio.run(submit_doctor_review(
        "c1", DoctorReviewRequest(doctor_action="approved"), db, clinician
    ))
    assert first.thread_status == "approved"
    with pytest.raises(HTTPException) as repeated_review:
        asyncio.run(submit_doctor_review(
            "c1", DoctorReviewRequest(doctor_action="approved"), db, clinician
        ))
    assert repeated_review.value.status_code == 409

    delivered = asyncio.run(deliver_consultation("c1", db, clinician))
    repeated_delivery = asyncio.run(deliver_consultation("c1", db, clinician))
    assert delivered.thread_status == repeated_delivery.thread_status == "delivered"
    assert db.commit.call_count == 2  # one review and one delivery only
    assert query.with_for_update.call_count == 4


def test_red_flag_rejects_ordinary_approval_edit_and_delivery():
    clinician = Principal(2, "doctor", "doctor", None, "Doctor")

    for action in ("approved", "edited"):
        row = SimpleNamespace(
            id="red-flag-1", patient_id="patient-a",
            thread_status="awaiting_doctor", doctor_action=None,
            is_red_flag_override=True,
        )
        db = MagicMock()
        db.query.return_value = _query_returning(row)
        with pytest.raises(HTTPException) as exc:
            asyncio.run(submit_doctor_review(
                row.id,
                DoctorReviewRequest(doctor_action=action, final_response="Ordinary response"),
                db,
                clinician,
            ))
        assert exc.value.status_code == 409
        assert "emergency guidance remains active" in exc.value.detail
        db.rollback.assert_called_once()
        db.commit.assert_not_called()

    # Rejection remains a valid way to close an incorrectly flagged item; it
    # does not create patient-deliverable response text.
    rejected = SimpleNamespace(
        id="red-flag-2", patient_id="patient-a",
        thread_status="awaiting_doctor", doctor_action=None,
        is_red_flag_override=True, ai_draft_json=None, reject_reason=None,
        final_response=None, edit_categories_json=None,
        consultation_edit_weight=None, doctor_review_seconds=None,
        doctor_reviewed_at=None, edit_distance_chars=None,
        edit_distance_words=None, edr_char=None, edr_word=None,
    )
    reject_db = MagicMock()
    reject_db.query.return_value = _query_returning(rejected)
    result = asyncio.run(submit_doctor_review(
        rejected.id,
        DoctorReviewRequest(doctor_action="rejected", reject_reason="false_positive"),
        reject_db,
        clinician,
    ))
    assert result.thread_status == "rejected"
    assert result.final_response is None

    # Defense in depth: a legacy row approved before this guard cannot be
    # released by the ordinary delivery endpoint.
    approved = SimpleNamespace(
        id="red-flag-legacy", patient_id="patient-a",
        thread_status="approved", doctor_action="approved",
        is_red_flag_override=True, final_response="Legacy approved response",
        delivered_at=None,
    )
    delivery_db = MagicMock()
    delivery_db.query.return_value = _query_returning(approved)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(deliver_consultation(approved.id, delivery_db, clinician))
    assert exc.value.status_code == 409
    assert "emergency guidance remains active" in exc.value.detail
    delivery_db.rollback.assert_called_once()
    delivery_db.commit.assert_not_called()


def test_delivered_legacy_red_flag_still_displays_emergency_guidance():
    patient = Principal(1, "patient", "patient", "patient-a", None)
    row = SimpleNamespace(
        id="red-flag-delivered", patient_id="patient-a",
        query_text="I have severe chest pain", thread_status="delivered",
        final_response="A response released before the emergency guard.",
        is_red_flag_override=True, delivered_at=dt.datetime(2026, 1, 1),
        created_at=dt.datetime(2026, 1, 1),
    )
    db = MagicMock()
    db.query.return_value = _query_returning(row)

    result = asyncio.run(get_patient_consultation(
        row.patient_id, row.id, db, patient
    ))
    assert result.thread_status == "delivered"
    assert result.message == EMERGENCY_PORTAL_GUIDANCE
    assert result.final_response == row.final_response


def test_normalization_preserves_meaning_and_standardizes_whitespace():
    result = normalize_query_concepts("  What   does my creatinine mean?  ")
    assert result["raw_query"] == "What   does my creatinine mean?"
    assert result["normalized_text"] == "What does my creatinine mean?"
    assert result["resolved_concepts"][0]["canonical_label"] == "Creatinine"


def test_unverified_kb_fails_closed_without_calling_chroma(monkeypatch):
    monkeypatch.setattr(settings, "kb_retrieval_enabled", False)
    db = MagicMock()
    db.refresh.side_effect = lambda value: None
    with (
        patch("backend.app.pipeline.orchestrator.evaluate_red_flags", return_value={"has_firm_hit": False}),
        patch("backend.app.pipeline.orchestrator.classify_intent", return_value={
            "intent": "general_health_info", "intent_confidence": 0.9,
            "intent_probs": {"general_health_info": 0.9}, "route": "draft",
            "embedding": MagicMock(), "is_dual_intent": False,
            "secondary_intent": None,
        }),
        patch("backend.app.pipeline.orchestrator.classify_urgency", return_value={
            "urgency_classifier": "routine", "urgency_score": 0.9,
            "urgency_probs": {"routine": 0.9},
        }),
        patch("backend.app.pipeline.orchestrator.retrieve_ehr", return_value=[]),
        patch("backend.app.pipeline.orchestrator.retrieve_kb") as retrieve_kb,
    ):
        result = run_pipeline("patient-a", "What is hypertension?", db)
    assert result.skip_reason == "kb_artifact_unverified"
    assert result.validation_status == "manual_required"
    retrieve_kb.assert_not_called()


def test_firm_red_flag_precedes_classifier_failure():
    db = MagicMock()
    db.refresh.side_effect = lambda value: None
    with (
        patch("backend.app.pipeline.orchestrator.evaluate_red_flags", return_value={
            "has_firm_hit": True, "hit_type": "firm", "primary_category": "chest_pain",
            "soft_hits": [],
        }),
        patch("backend.app.pipeline.orchestrator.classify_intent", side_effect=RuntimeError("offline")) as classifier,
    ):
        result = run_pipeline("patient-a", "I have severe chest pain", db)
    assert result.skip_reason == "emergency"
    assert result.urgency_final == "urgent"
    assert result.is_red_flag_override is True
    classifier.assert_not_called()


def test_empty_ehr_collections_are_unavailable_not_fabricated():
    patient = SimpleNamespace(
        id="patient-a", first_name="Synthetic", last_name="Patient",
        birth_date=None, gender=None, address=None, city=None, state=None,
    )
    db = MagicMock()
    db.query.side_effect = [_query_returning(patient)] + [_query_returning([]) for _ in range(8)]
    clinician = Principal(2, "doctor", "doctor", None, "Doctor")
    result = asyncio.run(get_patient_ehr("patient-a", db, clinician))
    assert result["gender"] is None
    assert result["age"] is None
    assert result["address"] is None
    assert result["allergies"] == []
    assert result["allergyInformationStatus"] == "no_records_available"
    assert result["medications"] == []
    assert result["labResults"] == []
