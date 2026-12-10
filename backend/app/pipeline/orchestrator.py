"""
D:\\CarePilotAI\\backend\\app\\pipeline\\orchestrator.py

Full Pillar B Pipeline Orchestrator (P1 → P8).
Runs all stages in sequence: B1 receipt → B2 classify → B3 retrieve → B4 generate → B5 validate → B6 queue.

Ablation arms (threaded through every stage):
  full            — EHR + KB + classifier urgency
  no_ehr          — KB only (B3.1 skipped)
  no_classifier   — intent always runs; urgency from LLM self-report
  unified_context — EHR + KB with unified prompt format

Invariants enforced here:
  I1: No AI text reaches patient without doctor approval (Pillar C gate)
  I3: Firm red-flag hit always forces urgency=urgent in every arm
"""
from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

from sqlalchemy.orm import Session

from backend.app.pipeline.redflag import evaluate_red_flags
from backend.app.pipeline.normalize import normalize_query_concepts
from backend.app.pipeline.classify import classify_intent, classify_urgency
from backend.app.pipeline.retrieve_ehr import retrieve_ehr, EHRChunk
from backend.app.pipeline.retrieve_kb import retrieve_kb, KBChunk
from backend.app.pipeline.extract_document import retrieve_patient_document_chunks
from backend.app.pipeline.detect_context_gaps import run_d17_checks
from backend.app.pipeline.generate import (
    generate_draft, load_edit_memory, compute_consultation_edit_weight,
    EDIT_CATEGORIES_TEMPLATE,
)
from backend.app.pipeline.validate import get_effective_nli_thresholds, validate_draft
from backend.app.core.telemetry import (
    record_llm_latency,
    record_pipeline_outcome,
    record_redflag,
    start_span,
)
from backend.app.db.models_v3 import Consultation


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_retrieval_trace(
    ehr_chunks: list[EHRChunk],
    kb_chunks: list[KBChunk],
    ehr_loinc_codes: list[str],
    is_dual_intent: bool = False,
    secondary_intent: str | None = None,
) -> dict:
    """Build retrieval_trace_json logged to the consultations table."""
    return {
        "ehr_query_loinc_codes": ehr_loinc_codes,
        "ehr_rows_returned": len(ehr_chunks),
        "ehr_outlier_count": sum(1 for c in ehr_chunks if c.is_outlier),
        "ehr_chunk_ids": [c.stable_eid for c in ehr_chunks],
        "is_dual_intent": is_dual_intent,
        "secondary_intent": secondary_intent,
        "kb_rrf_top_chunks": [
            {
                "chunk_id": c.chunk_id,
                "score_rrf": c.score_rrf,
                "score_rerank": getattr(c, "score_rerank", 0.0),
                "is_stale": bool(getattr(c, "is_stale", False)),
            }
            for c in kb_chunks
        ],
        "kb_stale_chunk_count": sum(1 for c in kb_chunks if getattr(c, "is_stale", False)),
    }


def _get_patient_context(patient_id: str, db: Session) -> dict:
    """Fetch minimal patient context for prompt construction."""
    from sqlalchemy import text
    row = db.execute(
        text("""
            SELECT first_name, last_name, birth_date,
                   (SELECT STRING_AGG(description, ', ') FROM (
                        SELECT description FROM conditions
                        WHERE patient_id = p.id AND stop_date IS NULL
                        ORDER BY start_date DESC NULLS LAST LIMIT 5
                    ) recent_conditions) AS conditions,
                   (SELECT STRING_AGG(description, ', ') FROM (
                        SELECT description FROM prescriptions
                        WHERE patient_id = p.id AND stop_date IS NULL
                        ORDER BY start_date DESC NULLS LAST LIMIT 5
                    ) recent_prescriptions) AS medications
            FROM patients p WHERE p.id = :pid
        """),
        {"pid": patient_id},
    ).fetchone()

    if not row:
        return {"first_name": "Patient", "age": "unavailable",
                "conditions": "unavailable", "medications": "unavailable"}

    age = "unavailable"
    if row.birth_date:
        today = datetime.date.today()
        age = str(
            today.year - row.birth_date.year
            - ((today.month, today.day) < (row.birth_date.month, row.birth_date.day))
        )

    return {
        "first_name": row.first_name or "Patient",
        "age": age,
        "conditions": row.conditions or "unavailable (no records returned)",
        "medications": row.medications or "unavailable (no records returned)",
    }


def _finalize_manual_required(
    consultation: Consultation, reason: str, db: Session
) -> Consultation:
    consultation.skip_reason = reason
    consultation.thread_status = "awaiting_doctor"
    consultation.validation_status = "manual_required"
    consultation.is_high_priority = consultation.urgency_final == "urgent"
    consultation.updated_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    db.add(consultation)
    db.commit()
    db.refresh(consultation)
    record_pipeline_outcome(
        ablation_arm=consultation.ablation_arm,
        validation_status=consultation.validation_status,
        is_red_flag_override=bool(getattr(consultation, "is_red_flag_override", False)),
        skip_reason=reason,
    )
    return consultation


def _finalize_emergency(
    consultation: Consultation, redflag: dict, db: Session
) -> Consultation:
    """Firm red-flag: route to priority queue without draft."""
    consultation.skip_reason = "emergency"
    consultation.thread_status = "awaiting_doctor"
    consultation.is_high_priority = True
    consultation.is_red_flag_override = True
    consultation.urgency_final = "urgent"
    consultation.validation_status = "manual_required"
    consultation.updated_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    db.add(consultation)
    db.commit()
    db.refresh(consultation)
    record_pipeline_outcome(
        ablation_arm=consultation.ablation_arm,
        validation_status=consultation.validation_status,
        is_red_flag_override=True,
        skip_reason="emergency",
    )
    return consultation


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

def _run_clinical_stages(
    consultation: Consultation,
    *,
    patient_id: str,
    query_text: str,
    db: Session,
    ehr_db: Session | None = None,
    ablation_config: str = "full",
    edit_memory: bool = False,
    conversation_history: list[dict] | None = None,
) -> Consultation:
    """
    Execute B2 → B6 clinical RAG stages onto an existing Consultation row.
    `db` is the live consultations database; `ehr_db` is the read-only Synthea EHR DB.
    """
    ehr_session = ehr_db or db
    # ── B2: Red-flag check ────────────────────────────────────────────────────
    try:
        redflag = evaluate_red_flags(query_text)
    except Exception:
        # Fail closed if the deterministic safety gate itself is unavailable.
        consultation.ai_draft_json = None
        consultation.urgency_final = "urgent"
        consultation.is_high_priority = True
        return _finalize_manual_required(consultation, "redflag_check_failed", db)
    consultation.redflag_hit_type = redflag.get("hit_type", "none")
    consultation.redflag_category = redflag.get("primary_category")
    consultation.redflag_soft_hits = redflag.get("soft_hits", [])
    record_redflag(consultation.redflag_hit_type)
    consultation.is_red_flag_override = bool(
        getattr(consultation, "is_red_flag_override", False) or redflag.get("has_firm_hit", False)
    )

    # Firm red flags take precedence over every model or service dependency.
    if consultation.is_red_flag_override or redflag.get("has_firm_hit"):
        consultation.ai_draft_json = None
        consultation.urgency_final = "urgent"
        consultation.urgency_agreement = "redflag_upgraded"
        return _finalize_emergency(consultation, redflag, db)

    # ── B2: Normalization ─────────────────────────────────────────────────────
    try:
        norm = normalize_query_concepts(query_text)
    except Exception:
        consultation.ai_draft_json = None
        return _finalize_manual_required(consultation, "normalization_failed", db)
    consultation.normalized_query = norm.get("normalized_text", query_text.strip())
    consultation.normalization_trace = norm.get("resolved_concepts", [])

    # ── B2: Intent classification — ALWAYS runs in every arm (C11) ───────────
    try:
        intent_result = classify_intent(query_text)
    except Exception:
        consultation.ai_draft_json = None
        return _finalize_manual_required(consultation, "intent_classification_failed", db)
    consultation.intent = intent_result["intent"]
    consultation.intent_prob = intent_result["intent_confidence"]
    consultation.intent_probs_json = intent_result["intent_probs"]

    # Unsupported-route safety gate — runs in every arm (firm red-flag checked prior)
    if intent_result["route"] == "unsupported":
        consultation.ai_draft_json = None
        consultation.urgency_final = "routine"
        consultation.urgency_agreement = "agree"
        return _finalize_manual_required(consultation, "unsupported_intent", db)

    # ── B2: Urgency classification — SKIPPED in no_classifier arm (C11) ──────
    urgency_final: str | None = None

    if ablation_config != "no_classifier":
        try:
            urgency_result = classify_urgency(
                query_text, embedding=intent_result["embedding"]
            )
        except Exception:
            consultation.ai_draft_json = None
            return _finalize_manual_required(consultation, "urgency_classification_failed", db)
        if urgency_result.get("urgency_classifier") not in {"routine", "soon", "urgent"}:
            consultation.ai_draft_json = None
            return _finalize_manual_required(consultation, "unknown_urgency_class", db)
        consultation.urgency = urgency_result["urgency_classifier"]
        consultation.urgency_score = urgency_result["urgency_score"]
        consultation.urgency_probs_json = urgency_result["urgency_probs"]

        urgency_final = urgency_result["urgency_classifier"]
        consultation.urgency_agreement = "agree"
    else:
        # no_classifier: urgency resolved after B4
        consultation.urgency_agreement = "self_reported"

    consultation.urgency_final = urgency_final or "routine"  # temp placeholder

    # ── B3: Retrieval ─────────────────────────────────────────────────────────
    resolved_concepts = norm.get("resolved_concepts", [])
    ehr_loinc = list(dict.fromkeys(
        c["loinc_code"]
        if c.get("loinc_code")
        else c["concept_id"].split("LOINC:", 1)[1]
        for c in resolved_concepts
        if c.get("loinc_code")
        or (isinstance(c.get("concept_id"), str) and "LOINC:" in c["concept_id"])
    ))

    if ablation_config == "no_ehr":
        ehr_chunks: list[EHRChunk] = []
        consultation.retrieval_config = "kb_only"
    else:
        try:
            ehr_chunks = retrieve_ehr(
                patient_id=patient_id,
                normalized_concepts=resolved_concepts,
                intent=consultation.intent,
                db=ehr_session,
                secondary_intent=intent_result.get("secondary_intent"),
                is_dual_intent=intent_result.get("is_dual_intent", False),
                query_text=query_text,
            )
            doc_chunks = retrieve_patient_document_chunks(
                patient_id=patient_id,
                query_text=query_text,
                normalized_concepts=resolved_concepts,
                consult_db=db,
            )
            if doc_chunks:
                ehr_chunks.extend(doc_chunks)
        except Exception:
            consultation.ai_draft_json = None
            return _finalize_manual_required(consultation, "ehr_retrieval_failed", db)
        consultation.retrieval_config = (
            "unified_ehr_kb" if ablation_config == "unified_context" else "ehr_and_kb"
        )

    consultation.ehr_chunks_json = [c.to_dict() for c in ehr_chunks]

    from backend.app.core.settings import settings
    if not settings.kb_retrieval_enabled:
        consultation.ai_draft_json = None
        return _finalize_manual_required(consultation, "kb_artifact_unverified", db)
    try:
        kb_chunks: list[KBChunk] = retrieve_kb(query_text, resolved_concepts)
    except Exception:
        consultation.ai_draft_json = None
        return _finalize_manual_required(consultation, "kb_retrieval_failed", db)

    # Log retrieval trace
    consultation.ehr_chunks_json = [c.to_dict() for c in ehr_chunks]
    consultation.kb_chunks_json = [c.to_dict() for c in kb_chunks]
    consultation.retrieval_trace_json = _build_retrieval_trace(
        ehr_chunks,
        kb_chunks,
        ehr_loinc,
        is_dual_intent=intent_result.get("is_dual_intent", False),
        secondary_intent=intent_result.get("secondary_intent"),
    )
    consultation.outlier_chunk_count = sum(1 for c in ehr_chunks if c.is_outlier)

    # ── B3.3: D17 conflict / missing-context detection ────────────────────────
    d17 = run_d17_checks(resolved_concepts, ehr_chunks, kb_chunks, intent=consultation.intent)
    consultation.patient_ehr_mismatch_flag = d17["patient_ehr_mismatch"]
    consultation.missing_context_flag = d17["missing_context"]

    if d17["manual_required"]:
        consultation.ai_draft_json = None
        return _finalize_manual_required(consultation, d17["reason"], db)

    # ── B4: Edit memory (D6) ──────────────────────────────────────────────────
    edit_memory_records: list[dict] = []
    consultation.edit_memory_used = edit_memory
    if edit_memory:
        try:
            edit_memory_records = load_edit_memory(patient_id, db)
        except Exception:
            consultation.ai_draft_json = None
            return _finalize_manual_required(consultation, "edit_memory_failed", db)
        consultation.edit_memory_json = edit_memory_records or None

    # ── B4: LLM draft generation ──────────────────────────────────────────────
    try:
        patient_ctx = _get_patient_context(patient_id, ehr_session)
    except Exception:
        consultation.ai_draft_json = None
        return _finalize_manual_required(consultation, "patient_context_failed", db)

    prompt_query = query_text
    if conversation_history:
        recent_turns = "\n".join(
            f"- {turn.get('role', 'user').upper()}: {str(turn.get('content', ''))[:300]}"
            for turn in conversation_history[-4:]
        )
        prompt_query = f"Conversation history:\n{recent_turns}\n\nLatest patient follow-up: {query_text}"

    try:
        with start_span("carepilot.b4_generate", {"ablation_arm": ablation_config}):
            draft = generate_draft(
                patient=patient_ctx,
                ehr_chunks=ehr_chunks,
                kb_chunks=kb_chunks,
                query_text=prompt_query,
                intent=consultation.intent,
                urgency_final=urgency_final,
                ablation_config=ablation_config,
                edit_memory_records=edit_memory_records,
            )
    except Exception:
        consultation.ai_draft_json = None
        return _finalize_manual_required(consultation, "generation_service_failed", db)

    if draft is None:
        # JSON parse failed on both attempts
        consultation.ai_draft_json = None
        return _finalize_manual_required(consultation, "generation_parse_failed", db)

    consultation.ai_draft_json = draft.to_dict()
    consultation.llm_model = draft.llm_model
    consultation.generation_latency_ms = draft.generation_latency_ms
    consultation.llm_urgency_self_reported = draft.urgency_assessment
    record_llm_latency(draft.llm_model, ablation_config, draft.generation_latency_ms)

    # Resolve urgency_final for no_classifier arm
    if ablation_config == "no_classifier" and urgency_final is None:
        urgency_final = draft.urgency_assessment
        if urgency_final not in {"routine", "soon", "urgent"}:
            consultation.ai_draft_json = None
            return _finalize_manual_required(consultation, "unknown_urgency_class", db)
    consultation.urgency_final = urgency_final or "routine"

    # ── B5: Faithfulness validation ───────────────────────────────────────────
    with start_span("carepilot.b5_validate", {"ablation_arm": ablation_config}):
        try:
            effective_thresholds = get_effective_nli_thresholds()
            validation = validate_draft(
                draft, ehr_chunks, kb_chunks,
                coverage_threshold=settings.faithfulness_threshold,
                nli_pass_threshold=effective_thresholds["nli_pass_threshold"],
                nli_warn_threshold=effective_thresholds["nli_warn_threshold"],
                contradiction_ceiling=effective_thresholds["contradiction_ceiling"],
            )
        except Exception:
            consultation.ai_draft_json = None
            return _finalize_manual_required(consultation, "validation_service_failed", db)

    consultation.faithfulness_score = validation.citation_coverage
    consultation.faithfulness_details = {"per_sentence": validation.per_sentence}
    consultation.citation_validity_score = validation.citation_validity
    consultation.citation_entailment_score = validation.avg_nli_entailment
    consultation.validation_status = validation.validation_status
    consultation.has_outlier_only_sentence = validation.has_outlier_only_sentence

    if validation.validation_status == "manual_required":
        return _finalize_manual_required(consultation, "validation_failed", db)

    # ── B6: Doctor queue dispatch ─────────────────────────────────────────────
    consultation.skip_reason = None
    consultation.thread_status = "awaiting_doctor"
    consultation.is_high_priority = (consultation.urgency_final == "urgent")
    consultation.updated_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    db.add(consultation)
    db.commit()
    db.refresh(consultation)
    record_pipeline_outcome(
        ablation_arm=consultation.ablation_arm,
        validation_status=consultation.validation_status,
        is_red_flag_override=bool(getattr(consultation, "is_red_flag_override", False)),
    )
    return consultation


def enqueue_consultation_receipt(
    patient_id: str,
    query_text: str,
    db: Session,
    *,
    ablation_config: str = "full",
    edit_memory: bool = False,
    is_eval: bool = False,
) -> Consultation:
    """
    Fast synchronous B1 receipt + deterministic red-flag pre-check for async execution.

    - Firm red flags fail closed immediately (`thread_status='awaiting_doctor'`, urgent).
    - Non-red-flag queries persist as `thread_status='processing'`, `validation_status='pending'`
      so B2->B5 execute out-of-band in the background worker without blocking FastAPI.
    """
    if ablation_config == "no_classifier" and not is_eval:
        raise PermissionError(
            "Ablation arm 'no_classifier' requires explicit evaluation authorization (is_eval=True)."
        )

    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    consultation = Consultation(
        id=str(uuid.uuid4()),
        patient_id=patient_id,
        query_text=query_text,
        query_received_at=now,
        ablation_arm=ablation_config,
        retrieval_config=ablation_config,
        prompt_version="v1",
        is_eval=is_eval,
        edit_memory_used=edit_memory,
        created_at=now,
        updated_at=now,
    )
    db.add(consultation)
    db.flush()

    try:
        redflag = evaluate_red_flags(query_text)
    except Exception:
        consultation.ai_draft_json = None
        consultation.urgency_final = "urgent"
        consultation.is_high_priority = True
        return _finalize_manual_required(consultation, "redflag_check_failed", db)

    consultation.redflag_hit_type = redflag.get("hit_type", "none")
    consultation.redflag_category = redflag.get("primary_category")
    consultation.redflag_soft_hits = redflag.get("soft_hits", [])
    consultation.is_red_flag_override = bool(redflag.get("has_firm_hit", False))
    record_redflag(consultation.redflag_hit_type)

    if consultation.is_red_flag_override:
        consultation.ai_draft_json = None
        consultation.urgency_final = "urgent"
        consultation.urgency_agreement = "redflag_upgraded"
        return _finalize_emergency(consultation, redflag, db)

    consultation.thread_status = "processing"
    consultation.validation_status = "pending"
    db.commit()
    db.refresh(consultation)
    return consultation


def run_pipeline(
    patient_id: str,
    query_text: str,
    db: Session,
    ablation_config: str = "full",
    edit_memory: bool = False,
    is_eval: bool = False,
    eval_run_id: int | None = None,
    ehr_db: Session | None = None,
) -> Consultation:
    """
    Full B1→B6 pipeline orchestrator.

    Args:
        patient_id:      Stable patient UUID
        query_text:      Raw patient query text
        db:              SQLAlchemy session
        ablation_config: One of: full | no_ehr | no_classifier | unified_context
        edit_memory:     If True, inject D6 prior approved responses into B4 prompt
        is_eval:         Authorization flag required for eval-only ablations like no_classifier
        eval_run_id:     Optional FK linking row to eval_runs table for Pillar C harness

    Returns:
        Consultation ORM object (committed to DB)
    """
    # Authorization Gate: no_classifier arm is strictly restricted to eval runs
    if ablation_config == "no_classifier" and not is_eval:
        raise PermissionError(
            "Ablation arm 'no_classifier' requires explicit evaluation authorization (is_eval=True)."
        )

    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    # ── B1: Create consultation record ────────────────────────────────────────
    consultation = Consultation(
        id=str(uuid.uuid4()),
        patient_id=patient_id,
        query_text=query_text,
        query_received_at=now,
        ablation_arm=ablation_config,
        retrieval_config=ablation_config,
        prompt_version="v1",
        is_eval=is_eval,
        eval_run_id=eval_run_id,
        created_at=now,
        updated_at=now,
    )
    db.add(consultation)
    db.flush()

    return _run_clinical_stages(
        consultation,
        patient_id=patient_id,
        query_text=query_text,
        db=db,
        ehr_db=ehr_db,
        ablation_config=ablation_config,
        edit_memory=edit_memory,
    )


def run_followup_pipeline(
    consultation: Consultation,
    followup_text: str,
    conversation_history: list[dict],
    db: Session,
    ehr_db: Session | None = None,
) -> Consultation:
    """
    Refresh RAG retrieval, draft generation, and NLI validation for a multi-turn
    patient follow-up reply on an existing consultation.
    """
    return _run_clinical_stages(
        consultation,
        patient_id=consultation.patient_id,
        query_text=followup_text,
        db=db,
        ehr_db=ehr_db,
        ablation_config=consultation.ablation_arm or "full",
        edit_memory=bool(getattr(consultation, "edit_memory_used", False)),
        conversation_history=conversation_history,
    )
