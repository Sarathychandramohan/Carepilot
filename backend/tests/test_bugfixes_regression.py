"""Focused unit regression tests for BUG-05, BUG-06, BUG-07, and BUG-08."""
from __future__ import annotations

import asyncio
import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.api.appointments import suggest_appointment_slot
from backend.app.api.patient import list_patients
from backend.app.core.auth import Principal
from backend.app.db.models_v3 import Base, Condition, Patient, Prescription
from backend.app.pipeline import orchestrator as orch_mod
from backend.app.pipeline import retrieve_kb as kb_mod


def test_bug05_suggest_appointment_slot_handles_soon_and_recommended_followup():
    """BUG-05: urgency='soon' uses 2-business-day lead and reads ai_draft_json['recommended_followup']."""
    consult = SimpleNamespace(
        id="c-bug05",
        patient_id="p-bug05",
        urgency_final="soon",
        is_red_flag_override=False,
        ai_draft_json={"recommended_followup": "within 48 hours"},
    )

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = consult
    mock_db.query.return_value.filter.return_value.all.return_value = []

    mock_ehr_db = MagicMock()
    mock_ehr_db.query.return_value.filter.return_value.count.return_value = 2

    clinician = Principal(user_id=1001, username="dr_patel", role="doctor", patient_id=None, full_name="Dr. Patel")
    out = suggest_appointment_slot(
        consultation_id="c-bug05",
        db=mock_db,
        ehr_db=mock_ehr_db,
        principal=clinician,
    )

    assert out.urgency == "soon"
    assert out.follow_up_window == "within 48 hours"
    assert "AI draft noted follow-up window: within 48 hours" in out.rationale


def test_bug06_orchestrator_extracts_loinc_codes_from_concept_id(monkeypatch):
    """BUG-06: normalized concepts emit 'concept_id': 'LOINC:...' which must populate ehr_query_loinc_codes."""
    captured_loinc: list[list[str]] = []

    monkeypatch.setattr(
        orch_mod,
        "evaluate_red_flags",
        lambda _q: {"has_firm_hit": False, "has_soft_hit": False, "hit_type": "none", "soft_hits": []},
    )
    monkeypatch.setattr(
        orch_mod,
        "normalize_query_concepts",
        lambda q: {
            "normalized_text": q,
            "resolved_concepts": [
                {"concept_id": "LOINC:2160-0", "domain": "lab", "canonical_label": "Creatinine", "is_negated": False},
                {"loinc_code": "4548-4", "domain": "lab", "canonical_label": "HbA1c", "is_negated": False},
            ],
            "temporal_tags": [],
        },
    )
    monkeypatch.setattr(
        orch_mod,
        "classify_intent",
        lambda _q: {
            "intent": "lab_result_query",
            "intent_confidence": 0.9,
            "route": "supported",
            "embedding": [0.0] * 384,
            "intent_probs": {},
            "is_dual_intent": False,
        },
    )
    monkeypatch.setattr(
        orch_mod,
        "classify_urgency",
        lambda _q, **_kw: {
            "urgency_classifier": "routine",
            "urgency_score": 0.1,
            "urgency_probs": {},
        },
    )
    monkeypatch.setattr(orch_mod, "retrieve_ehr", lambda **kwargs: [])
    monkeypatch.setattr(orch_mod, "retrieve_patient_document_chunks", lambda **kwargs: [])

    from backend.app.core.settings import settings

    monkeypatch.setattr(settings, "kb_retrieval_enabled", True)
    monkeypatch.setattr(orch_mod, "retrieve_kb", lambda _q, _c: [])

    orig_build_trace = orch_mod._build_retrieval_trace

    def _spy_build_trace(ehr_chunks, kb_chunks, ehr_loinc, **kwargs):
        captured_loinc.append(list(ehr_loinc))
        return orig_build_trace(ehr_chunks, kb_chunks, ehr_loinc, **kwargs)

    monkeypatch.setattr(orch_mod, "_build_retrieval_trace", _spy_build_trace)

    # Mock DB & EHR session to avoid touching PostgreSQL
    mock_db = MagicMock()
    mock_ehr_db = MagicMock()
    mock_ehr_db.query.return_value.filter.return_value.all.return_value = []

    try:
        orch_mod.run_pipeline(
            patient_id="test-pat",
            query_text="What is my creatinine and HbA1c?",
            db=mock_db,
            ehr_db=mock_ehr_db,
        )
    except Exception:
        pass  # downstream B4/B5 may not have live LLM/NLI; B3 trace already captured

    assert captured_loinc == [["2160-0", "4548-4"]]


def test_bug07_retrieve_kb_verifies_in_production_and_batches_chroma_gets(monkeypatch, tmp_path):
    """BUG-07: production _get_embedder verifies manifest SHA-256, and retrieve_kb batches Chroma gets."""
    from backend.app.core import offline_artifacts
    from backend.app.core.settings import settings

    # Part 1: Verify production snapshot guard runs when APP_ENV=production
    monkeypatch.setattr(kb_mod, "_EMBEDDER", None)
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "embedding_model_path", str(tmp_path.resolve()))

    verify_calls = []

    def fake_verify(*args, **kwargs):
        verify_calls.append(args)
        raise offline_artifacts.ArtifactIntegrityError("verified fail-closed")

    monkeypatch.setattr(offline_artifacts, "verify_model_snapshot", fake_verify)
    with pytest.raises(offline_artifacts.ArtifactIntegrityError, match="verified fail-closed"):
        kb_mod._get_embedder()
    assert verify_calls == [("embedding",)]

    # Part 2: Batched collection.get for BM25 hits missing from dense results
    monkeypatch.setattr(settings, "app_env", "dev")
    fake_embedder = SimpleNamespace(encode=lambda *_a, **_k: np.array([[0.1] * 384]))
    monkeypatch.setattr(kb_mod, "_EMBEDDER", fake_embedder)

    get_calls: list[list[str]] = []

    class FakeCollection:
        def query(self, **_kwargs):
            return {
                "ids": [["DOC1_chunk0000"]],
                "metadatas": [[{"doc_id": "DOC1", "source_name": "MedlinePlus"}]],
                "documents": [["Dense chunk text"]],
                "distances": [[0.1]],
            }

        def get(self, ids, include=None):
            get_calls.append(list(ids))
            return {
                "ids": list(ids),
                "documents": [f"Text for {cid}" for cid in ids],
                "metadatas": [{"doc_id": f"D_{i}", "source_name": "MedlinePlus"} for i, _ in enumerate(ids)],
            }

    class FakeBM25:
        def get_scores(self, _tokens):
            return [0.1, 5.0, 4.0, 3.0]

    monkeypatch.setattr(kb_mod, "_get_chroma_collection", lambda: FakeCollection())
    monkeypatch.setattr(kb_mod, "_get_bm25", lambda: (FakeBM25(), ["DOC1_chunk0000", "MISS1_chunk0000", "MISS2_chunk0000", "MISS3_chunk0000"]))

    from backend.app.pipeline import kb_freshness
    monkeypatch.setattr(kb_freshness, "get_doc_freshness", lambda *a, **k: {"is_stale": False, "published_date": None})

    monkeypatch.setattr(settings, "kb_rerank_candidate_k", 4)
    chunks = kb_mod.retrieve_kb("creatinine test", normalized_concepts=[], top_n=4)
    assert len(chunks) == 4
    # Must fetch all 3 missing BM25 chunks in a SINGLE batched collection.get call
    assert len(get_calls) == 1
    assert set(get_calls[0]) == {"MISS1_chunk0000", "MISS2_chunk0000", "MISS3_chunk0000"}


def test_bug08_list_patients_avoids_n_plus_1_queries():
    """BUG-08: list_patients uses aggregated GROUP BY counts instead of per-row lazy-loading."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[Patient.__table__, Condition.__table__, Prescription.__table__])
    Session = sessionmaker(bind=engine)

    with Session() as s:
        for i in range(10):
            pid = f"pat-{i}"
            s.add(Patient(id=pid, stable_eid=pid, first_name=f"First{i}", last_name=f"Last{i}", birth_date=datetime.date(1980, 1, 1)))
            for j in range(i % 3 + 1):
                s.add(Condition(id=f"c-{i}-{j}", stable_eid=f"c-{i}-{j}", patient_id=pid, code="123", description="Cond"))
            for k in range(i % 2):
                s.add(Prescription(id=f"rx-{i}-{k}", stable_eid=f"rx-{i}-{k}", patient_id=pid, code="456", description="Med"))
        s.commit()

    sql_statements: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _count_sql(_conn, _cursor, statement, _params, _ctx, _many):
        sql_statements.append(statement)

    clinician = Principal(user_id=1001, username="dr_patel", role="doctor", patient_id=None, full_name="Dr. Patel")
    with Session() as s:
        res = asyncio.run(list_patients(search=None, limit=50, offset=0, ehr_db=s, _principal=clinician))

    assert len(res) == 10
    # Exactly 3 SELECTs (patients + GROUP BY conditions + GROUP BY prescriptions), never 1 + 2*N = 21
    assert len(sql_statements) == 3
    by_id = {row["id"]: row for row in res}
    assert by_id["pat-0"]["conditionsCount"] == 1
    assert by_id["pat-0"]["medicationsCount"] == 0
    assert by_id["pat-1"]["conditionsCount"] == 2
    assert by_id["pat-1"]["medicationsCount"] == 1
