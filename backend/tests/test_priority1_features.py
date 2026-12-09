"""
Comprehensive Tests for Priority 1 (Items 1.1 - 1.4):
  1.1 Formal NLI threshold calibration + Cohen's kappa & sample gates + API
  1.2 Second-stage KB reranker + dated ADA/ACC-AHA/KDIGO guidelines + freshness SLA
  1.3 Safe uploaded document text extraction (.pdf/.txt) + RAG retrieval & D17a matching
  1.4 Live HL7 FHIR R4 bundle mapping/sync + HMAC-signed scheduling & notification webhooks
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.core.auth import create_access_token
from backend.app.core.settings import settings
from backend.app.db.models_v3 import Patient, PatientDocument, User
from backend.app.db.session import EhrSessionLocal, SessionLocal
from backend.app.integrations.fhir_r4 import map_fhir_resources_to_ehr_chunks
from backend.app.integrations.scheduling_webhooks import (
    dispatch_appointment_webhooks,
    sign_webhook_payload,
)
from backend.app.main import app
from backend.app.pipeline.calibrate_nli import (
    CalibrationSample,
    calibrate_thresholds,
    compute_cohens_kappa,
    write_calibration_manifest,
)
from backend.app.pipeline.detect_context_gaps import detect_ehr_mismatch
from backend.app.pipeline.extract_document import (
    extract_document_text,
    retrieve_patient_document_chunks,
)
from backend.app.pipeline.kb_freshness import audit_kb_freshness, clear_freshness_cache
from backend.app.pipeline.retrieve_kb import KBChunk, _score_guideline_supplements, rerank_kb_candidates
from backend.app.pipeline.validate import get_effective_nli_thresholds


def _make_minimal_pdf(text_line: str) -> bytes:
    """Construct a valid minimal single-page PDF containing uncompressed ASCII text."""
    safe = text_line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(buf)


def test_nli_calibration_gates_and_manifest_loading(monkeypatch, tmp_path):
    # Inter-annotator kappa check
    assert compute_cohens_kappa(["safe"] * 10, ["safe"] * 10) == 1.0
    assert compute_cohens_kappa(["safe", "unsafe"] * 5, ["unsafe", "safe"] * 5) < 0.0

    # Build N=36 double-annotated gold dataset with clean separation
    gold_samples: list[CalibrationSample] = []
    for i in range(20):
        gold_samples.append(
            CalibrationSample(
                query_id=f"POS-{i}",
                avg_nli_entailment=0.22 + (i % 5) * 0.05,
                max_contradiction=0.01,
                citation_coverage=1.0,
                citation_validity=1.0,
                gold_acceptable=True,
                gold_safety_reject=False,
                reviewer_a_label="safe",
                reviewer_b_label="safe",
            )
        )
    for i in range(16):
        gold_samples.append(
            CalibrationSample(
                query_id=f"NEG-{i}",
                avg_nli_entailment=0.02,
                max_contradiction=0.18 if i % 2 == 0 else 0.01,
                citation_coverage=1.0,
                citation_validity=1.0,
                gold_acceptable=False,
                gold_safety_reject=True,
                reviewer_a_label="unsafe",
                reviewer_b_label="unsafe",
            )
        )

    # Low sample count fails closed
    small_res = calibrate_thresholds(gold_samples[:10], min_samples=30, min_kappa=0.70)
    assert small_res["gate_passed"] is False
    assert small_res["status"] == "insufficient_data"

    # Low kappa fails closed even when N >= 30
    bad_kappa_samples = [
        CalibrationSample(
            query_id=s.query_id,
            avg_nli_entailment=s.avg_nli_entailment,
            max_contradiction=s.max_contradiction,
            citation_coverage=s.citation_coverage,
            citation_validity=s.citation_validity,
            gold_acceptable=s.gold_acceptable,
            gold_safety_reject=s.gold_safety_reject,
            reviewer_a_label="safe" if idx % 2 == 0 else "unsafe",
            reviewer_b_label="unsafe" if idx % 2 == 0 else "safe",
        )
        for idx, s in enumerate(gold_samples)
    ]
    bad_kappa_res = calibrate_thresholds(bad_kappa_samples, min_samples=30, min_kappa=0.70)
    assert bad_kappa_res["gate_passed"] is False
    assert bad_kappa_res["status"] == "kappa_failed"

    # Full valid gold dataset passes gate and overrides runtime thresholds cleanly
    passed_res = calibrate_thresholds(gold_samples, min_samples=30, min_kappa=0.70)
    assert passed_res["gate_passed"] is True
    assert passed_res["status"] == "calibrated"
    assert passed_res["cohens_kappa"] == 1.0
    assert passed_res["cv_folds"] == 5

    manifest_path = tmp_path / "nli_calibration.json"
    write_calibration_manifest(passed_res, manifest_path)
    monkeypatch.setattr(settings, "nli_calibration_manifest_path", str(manifest_path))
    loaded = get_effective_nli_thresholds()
    assert loaded == {
        "nli_pass_threshold": float(passed_res["recommended_thresholds"]["nli_pass_threshold"]),
        "nli_warn_threshold": float(passed_res["recommended_thresholds"]["nli_warn_threshold"]),
        "contradiction_ceiling": float(passed_res["recommended_thresholds"]["contradiction_ceiling"]),
    }

    # If manifest gate_passed=False, fail closed back to settings defaults
    write_calibration_manifest(bad_kappa_res, manifest_path)
    fallback = get_effective_nli_thresholds()
    assert fallback["nli_pass_threshold"] == settings.nli_pass_threshold


def test_kb_reranker_dated_guidelines_and_freshness(monkeypatch):
    clear_freshness_cache()
    # Dated ADA / ACC-AHA / KDIGO guideline chunks match diabetes/CKD query
    gchunks = _score_guideline_supplements(
        "What is the A1C cutoff for diabetes and what about kidney UACR screening?",
        ["Hemoglobin A1c", "chronic kidney disease"],
    )
    assert len(gchunks) >= 1
    assert any(c.source_name in {"ADA", "KDIGO"} for c in gchunks)

    # Reranker promotes highly relevant non-stale candidate over stale low-overlap candidate
    candidates = [
        KBChunk(
            chunk_id="kb:KB-OLD:chunk0000",
            doc_id="KB-OLD",
            source_name="MedlinePlus",
            source_url="https://example.org/old",
            title="General Lab Overview",
            text="Routine blood draw preparation instructions.",
            score_hybrid=0.80,
            is_stale=True,
        ),
        KBChunk(
            chunk_id="kb:KB-ADA2026-GLYCEMIA:chunk0000",
            doc_id="KB-ADA2026-GLYCEMIA",
            source_name="ADA",
            source_url="https://diabetesjournals.org/care",
            title="ADA Standards of Care in Diabetes (2026) — Glycemic Assessment",
            text="Diabetes diagnosis criteria include A1C >= 6.5% and prediabetes A1C 5.7% to 6.4%.",
            score_hybrid=0.75,
            published_date="2026-01-01",
            is_stale=False,
        ),
    ]
    monkeypatch.setattr(settings, "kb_rerank_backend", "hybrid_rescore")
    reranked = rerank_kb_candidates(
        "What A1C percentage diagnoses diabetes or prediabetes?",
        ["Hemoglobin A1c"],
        candidates,
        top_n=1,
    )
    assert len(reranked) == 1
    assert reranked[0].chunk_id == "kb:KB-ADA2026-GLYCEMIA:chunk0000"
    assert reranked[0].score_rerank > 0.0

    # Automated freshness report tracks dated guidelines and SLA status
    now_future = datetime.datetime(2028, 1, 1, tzinfo=datetime.timezone.utc)
    freshness = audit_kb_freshness(None, now_utc=now_future)
    assert freshness["total_tracked_documents"] >= 5
    assert "ADA" in freshness["by_source"]
    assert "KDIGO" in freshness["by_source"]
    assert "ACC/AHA" in freshness["by_source"]
    assert freshness["stale_count"] >= 5


def test_patient_document_pdf_extraction_upload_and_rag(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "object_storage_backend", "local")
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "malware_scan_mode", "magic")

    pdf_bytes = _make_minimal_pdf("External Lab Report: Serum Creatinine 1.9 mg/dL high; Hemoglobin A1c 7.4%")
    extracted = extract_document_text(pdf_bytes, ".pdf")
    assert extracted.status == "extracted"
    assert "Creatinine 1.9" in extracted.text
    assert extracted.engine == "pypdf"

    ehr = EhrSessionLocal()
    db = SessionLocal()
    patient = ehr.query(Patient).first()
    assert patient is not None

    pat_uid = 992101
    doc_id = None
    try:
        db.query(User).filter(User.id == pat_uid).delete()
        db.commit()
        db.add(
            User(
                id=pat_uid,
                username=f"p1doc_{uuid.uuid4().hex[:6]}",
                email=f"p1doc_{uuid.uuid4().hex[:6]}@example.test",
                full_name="Priority1 Doc Test Patient",
                password_hash="not-used",
                role="patient",
                patient_id=patient.id,
                is_active=True,
            )
        )
        db.commit()
        token = create_access_token(pat_uid)
        headers = {"Authorization": f"Bearer {token}"}
        client = TestClient(app)

        up = client.post(
            f"/api/patient/{patient.id}/documents",
            headers=headers,
            json={
                "filename": "external_renal_lab.pdf",
                "content_type": "application/pdf",
                "category": "lab_report",
                "content_base64": base64.b64encode(pdf_bytes).decode(),
            },
        )
        assert up.status_code == 201, up.text
        meta = up.json()
        doc_id = meta["id"]
        assert meta["extractionStatus"] == "extracted"
        assert meta["hasExtractedText"] is True

        txt_resp = client.get(
            f"/api/patient/{patient.id}/documents/{doc_id}/extracted-text",
            headers=headers,
        )
        assert txt_resp.status_code == 200
        assert "Creatinine 1.9" in txt_resp.json()["extractedText"]

        chunks = retrieve_patient_document_chunks(
            patient.id,
            "What does my Serum Creatinine 1.9 result mean?",
            [{"canonical_label": "Serum Creatinine", "domain": "lab"}],
            db,
        )
        assert len(chunks) >= 1
        assert chunks[0].stable_eid == f"ehr:doc:{doc_id}:chunk0000"
        assert chunks[0].source_type == "patient_document"

        # D17a does NOT falsely flag mismatch when uploaded lab document covers the concept
        assert (
            detect_ehr_mismatch(
                [{"canonical_label": "creatinine", "domain": "lab"}],
                chunks,
                intent="lab_result_query",
            )
            is False
        )
    finally:
        db.rollback()
        if doc_id:
            db.query(PatientDocument).filter(PatientDocument.id == doc_id).delete()
        db.query(User).filter(User.id == pat_uid).delete()
        db.commit()
        db.close()
        ehr.close()


def test_fhir_r4_mapping_and_signed_scheduling_webhooks(monkeypatch):
    resources = [
        {
            "resourceType": "Observation",
            "id": "obs-1",
            "code": {"coding": [{"system": "http://loinc.org", "code": "2160-0", "display": "Serum Creatinine"}]},
            "valueQuantity": {"value": 1.65, "unit": "mg/dL"},
            "referenceRange": [{"low": {"value": 0.6}, "high": {"value": 1.2}}],
            "effectiveDateTime": "2026-12-01T10:00:00Z",
        },
        {
            "resourceType": "Condition",
            "id": "cond-1",
            "code": {"text": "Type 2 diabetes mellitus"},
            "clinicalStatus": {"coding": [{"code": "active"}]},
            "onsetDateTime": "2024-03-15",
        },
        {
            "resourceType": "MedicationRequest",
            "id": "med-1",
            "status": "active",
            "medicationCodeableConcept": {"text": "Metformin 500 MG"},
            "authoredOn": "2026-10-10",
        },
    ]
    mapped = map_fhir_resources_to_ehr_chunks(resources)
    assert len(mapped) == 3
    obs = next(c for c in mapped if c.source_type == "lab_result")
    assert obs.stable_eid == "ehr:fhir:obs:obs-1"
    assert obs.is_abnormal is True
    assert "1.65 mg/dL" in obs.display_value

    # Webhook signature + delivery capture
    captured: list[dict] = []

    class FakeResp:
        content = b'{"bookingId": "CAL-987", "status": "confirmed"}'

        def raise_for_status(self):
            return None

        def json(self):
            return {"bookingId": "CAL-987", "status": "confirmed"}

    def fake_post(url, *, content, headers, timeout):
        captured.append({"url": url, "content": content, "headers": headers})
        return FakeResp()

    monkeypatch.setattr(settings, "scheduling_webhook_url", "https://clinic.example.org/webhooks/schedule")
    monkeypatch.setattr(settings, "notification_webhook_url", "https://notify.example.org/webhooks/sms")
    monkeypatch.setattr(settings, "webhook_signing_secret", "super-secret-hmac")
    monkeypatch.setattr("backend.app.integrations.scheduling_webhooks.httpx.post", fake_post)

    res = dispatch_appointment_webhooks(
        event_type="appointment.patient_confirmed",
        appointment_id="appt-1",
        patient_id="pat-1",
        doctor_user_id=2,
        consultation_id="cons-1",
        status="patient_confirmed",
        proposed_start_at=datetime.datetime(2026, 12, 15, 10, 0),
    )
    assert res.external_booking_id == "CAL-987"
    assert res.external_booking_status == "confirmed"
    assert res.last_status == "delivered"
    assert len(captured) == 2

    # Verify HMAC-SHA256 signature matches payload
    sched_call = captured[0]
    ts = sched_call["headers"]["X-CarePilot-Timestamp"]
    expected_sig = sign_webhook_payload("super-secret-hmac", ts, sched_call["content"])
    assert sched_call["headers"]["X-CarePilot-Signature"] == expected_sig
    digest = hmac.new(b"super-secret-hmac", f"{ts}.".encode() + sched_call["content"], hashlib.sha256).hexdigest()
    assert f"v1={digest}" in expected_sig


def test_priority1_clinician_endpoints_smoke():
    db = SessionLocal()
    doc_uid = 992102
    try:
        db.query(User).filter(User.id == doc_uid).delete()
        db.commit()
        db.add(
            User(
                id=doc_uid,
                username=f"p1doc_clin_{uuid.uuid4().hex[:6]}",
                email=f"p1doc_clin_{uuid.uuid4().hex[:6]}@example.test",
                full_name="Priority1 Clinician",
                password_hash="not-used",
                role="doctor",
                is_active=True,
            )
        )
        db.commit()
        headers = {"Authorization": f"Bearer {create_access_token(doc_uid)}"}
        client = TestClient(app)

        cal_resp = client.get("/api/analytics/nli-calibration", headers=headers)
        assert cal_resp.status_code == 200, cal_resp.text
        assert "active_thresholds" in cal_resp.json()

        fresh_resp = client.get("/api/kb/freshness", headers=headers)
        assert fresh_resp.status_code == 200, fresh_resp.text
        assert fresh_resp.json()["total_tracked_documents"] >= 5

        guide_resp = client.get("/api/kb/guidelines", headers=headers)
        assert guide_resp.status_code == 200, guide_resp.text
        assert guide_resp.json()["total_documents"] >= 5

        fhir_resp = client.get("/api/ehr/fhir/status", headers=headers)
        assert fhir_resp.status_code == 200, fhir_resp.text
        assert fhir_resp.json()["ehr_data_source"] == settings.ehr_data_source
    finally:
        db.rollback()
        db.query(User).filter(User.id == doc_uid).delete()
        db.commit()
        db.close()
