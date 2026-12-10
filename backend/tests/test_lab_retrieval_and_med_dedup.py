"""Regression tests for lab/vital normalization, EHR retrieval fallbacks, and medication deduplication."""
from __future__ import annotations

import asyncio

from backend.app.api.patient import get_patient_ehr
from backend.app.core.auth import Principal
from backend.app.db.session import EhrSessionLocal
from backend.app.pipeline.normalize import normalize_query_concepts
from backend.app.pipeline.retrieve_ehr import retrieve_ehr


def test_heart_rate_and_vitals_normalize_to_loinc():
    norm = normalize_query_concepts("Can you explain my recent Heart rate and blood pressure results?")
    cids = {c["concept_id"] for c in norm["resolved_concepts"]}
    assert "LOINC:8867-4" in cids
    assert "LOINC:8480-6" in cids
    assert "LOINC:8462-4" in cids


def test_retrieve_ehr_fetches_labs_even_on_general_health_info_intent():
    pid = "36047b27-9044-b82c-67b8-517718583ae9"
    query = "My recent Heart rate results show 69 /min and 65 /min. Can you explain these?"
    norm = normalize_query_concepts(query)

    with EhrSessionLocal() as edb:
        chunks = retrieve_ehr(
            patient_id=pid,
            normalized_concepts=norm["resolved_concepts"],
            intent="general_health_info",
            db=edb,
            query_text=query,
        )
    lab_chunks = [c for c in chunks if c.source_type == "lab_result"]
    assert len(lab_chunks) > 0
    assert any("heart rate" in c.label.lower() for c in lab_chunks)

    med_chunks = [c for c in chunks if c.source_type == "prescription"]
    med_names = [c.label.strip().lower() for c in med_chunks]
    assert len(med_names) == len(set(med_names))


def test_get_patient_ehr_deduplicates_medications_by_name():
    pid = "36047b27-9044-b82c-67b8-517718583ae9"
    clinician = Principal(
        user_id=1001,
        username="dr_chen",
        role="doctor",
        patient_id=None,
        full_name="Dr. Chen",
    )
    with EhrSessionLocal() as edb:
        ehr = asyncio.run(get_patient_ehr(patient_id=pid, ehr_db=edb, principal=clinician))
    med_names = [(m["name"] or "").strip().lower() for m in ehr["medications"]]
    assert len(med_names) > 0
    assert len(med_names) == len(set(med_names))
