"""
D:\\CarePilotAI\\backend\\app\\api\\consult.py

POST /api/consult — Full Pillar B pipeline entry point.
GET  /api/consult/{consultation_id} — Retrieve a single consultation.

The endpoint accepts a patient query and runs the full P1→P8 orchestrator,
returning the resulting consultation record (with AI draft if pipeline passed,
or manual_required status if any gate failed).
"""
from __future__ import annotations

from typing import Optional
import hashlib
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

import datetime

from backend.app.db.models_v3 import Consultation, KBDocument, Patient
from backend.app.db.session import get_db, get_ehr_db
from backend.app.core.auth import (
    Principal,
    authorize_patient,
    get_current_principal,
    require_clinician,
    require_patient,
)
from backend.app.core.job_queue import enqueue_pipeline_job, publish_queue_event
from backend.app.core.rate_limit import rate_limit
from backend.app.core.settings import settings
from backend.app.pipeline.orchestrator import enqueue_consultation_receipt, run_pipeline
from backend.app.pipeline.generate import (
    EDIT_CATEGORIES_TEMPLATE,
    compute_consultation_edit_weight,
    compute_edit_distances,
    sanitize_delivery_text,
)

router = APIRouter(prefix="/api/consult", tags=["Pillar B — Consultation"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class ConsultRequest(BaseModel):
    patient_id: str = Field(..., description="Stable patient UUID")
    query_text: str = Field(..., min_length=3, max_length=2000)
    ablation_config: str = Field(
        default="full",
        description="Ablation arm: full | no_ehr | no_classifier | unified_context",
    )
    edit_memory: bool = Field(
        default=False,
        description="If True, inject D6 prior approved responses into draft prompt",
    )
    is_eval: bool = Field(
        default=False,
        description="If True, marks query as evaluation/benchmark run and excludes from clinical doctor queue",
    )


class ConsultResponse(BaseModel):
    consultation_id: str
    patient_id: str
    intent: Optional[str]
    urgency_final: Optional[str]
    urgency_agreement: Optional[str]
    validation_status: Optional[str]
    thread_status: str
    is_high_priority: bool
    is_red_flag_override: bool
    patient_ehr_mismatch_flag: Optional[bool]
    missing_context_flag: Optional[bool]
    has_draft: bool
    ablation_config: str
    is_eval: bool = False
    generation_latency_ms: Optional[int]
    faithfulness_score: Optional[float]
    citation_entailment_score: Optional[float]
    emergency_guidance: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class DoctorReviewRequest(BaseModel):
    doctor_action: str = Field(..., description="Action: 'approved' | 'edited' | 'rejected'")
    final_response: Optional[str] = Field(None, description="Doctor-approved final text sent to patient")
    reject_reason: Optional[str] = Field(None, description="Reason code if rejected")
    edit_categories: Optional[dict[str, int]] = Field(
        default=None,
        description="All 12 edit categories {cat: 0|1}. Defaults to no_change=1 if approved without edit.",
    )
    doctor_review_seconds: Optional[int] = Field(None, description="Duration of review in seconds")
    opened_sources: Optional[list[str]] = Field(default_factory=list, description="List of source IDs opened")
    claim_support_judgments: Optional[list[dict]] = Field(
        default=None,
        description="Optional per-sentence clinician claim support rubric tags (supported|partially_supported|unsupported)",
    )


class DoctorReviewResponse(BaseModel):
    consultation_id: str
    doctor_action: str
    thread_status: str
    final_response: Optional[str]
    edit_categories: dict[str, int]
    consultation_edit_weight: float
    edit_distance_chars: Optional[int]
    edit_distance_words: Optional[int]
    edr_char: Optional[float]
    edr_word: Optional[float]
    doctor_reviewed_at: str
    approval_version: int = 1
    claim_support_score: Optional[float] = None
    claim_support_json: Optional[list[dict]] = None


class DeliveryResponse(BaseModel):
    consultation_id: str
    patient_id: str
    thread_status: str
    final_response: str
    delivered_at: str
    approval_version: int = 1


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _iso_utc(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, datetime.datetime):
        return str(value)
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    return value.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post("", response_model=ConsultResponse, status_code=201, dependencies=[Depends(rate_limit("consult_submit", 10, 60))])
async def submit_consultation(
    req: ConsultRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_patient),
    ehr_db: Session = Depends(get_ehr_db),
) -> ConsultResponse:
    """
    Submit a patient query through the full Pillar B pipeline (P1→P8).

    - B2: red-flag check + intent classification (always) + urgency (arm-dependent)
    - B3: EHR retrieval + KB retrieval + D17 conflict detection
    - B4: LLM draft generation (local model only)
    - B5: Faithfulness validation
    - B6: Doctor queue dispatch

    Returns the consultation record with pipeline outcomes.
    """
    if req.ablation_config != "full" or req.is_eval or req.edit_memory:
        raise HTTPException(
            status_code=403,
            detail="Patient submissions must use the standard clinical pipeline",
        )
    if req.patient_id != principal.patient_id:
        raise HTTPException(status_code=403, detail="Cannot submit for another patient")
    ehr_session = ehr_db if isinstance(ehr_db, Session) else db
    if not ehr_session.query(Patient.id).filter(Patient.id == principal.patient_id).first():
        raise HTTPException(status_code=404, detail="Linked patient record not found")

    exec_mode = (getattr(settings, "pipeline_execution_mode", "inline") or "inline").strip().lower()
    try:
        if exec_mode == "async":
            consultation = enqueue_consultation_receipt(
                patient_id=principal.patient_id,
                query_text=req.query_text,
                db=db,
                ablation_config=req.ablation_config,
                edit_memory=req.edit_memory,
                is_eval=req.is_eval,
            )
            if not consultation.is_red_flag_override:
                enqueue_pipeline_job({"job_type": "initial", "consultation_id": consultation.id})
        else:
            consultation = run_pipeline(
                patient_id=principal.patient_id,
                query_text=req.query_text,
                db=db,
                ehr_db=ehr_session,
                ablation_config=req.ablation_config,
                edit_memory=req.edit_memory,
                is_eval=req.is_eval,
            )
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("Consultation pipeline failed before a safe response was persisted")
        raise HTTPException(
            status_code=503,
            detail="The consultation could not be processed or saved; please retry safely",
        )

    publish_queue_event({
        "type": "consultation_queued",
        "consultation_id": consultation.id,
        "thread_status": consultation.thread_status,
        "is_high_priority": bool(consultation.is_high_priority),
        "is_red_flag_override": bool(consultation.is_red_flag_override),
    })

    return ConsultResponse(
        consultation_id=consultation.id,
        patient_id=consultation.patient_id,
        intent=consultation.intent,
        urgency_final=consultation.urgency_final,
        urgency_agreement=getattr(consultation, "urgency_agreement", None),
        validation_status=consultation.validation_status,
        thread_status=consultation.thread_status,
        is_high_priority=bool(consultation.is_high_priority),
        is_red_flag_override=bool(consultation.is_red_flag_override),
        patient_ehr_mismatch_flag=getattr(consultation, "patient_ehr_mismatch_flag", None),
        missing_context_flag=getattr(consultation, "missing_context_flag", None),
        has_draft=consultation.ai_draft_json is not None,
        ablation_config=consultation.ablation_arm or req.ablation_config,
        is_eval=bool(getattr(consultation, "is_eval", False)),
        generation_latency_ms=consultation.generation_latency_ms,
        faithfulness_score=consultation.faithfulness_score,
        citation_entailment_score=consultation.citation_entailment_score,
        emergency_guidance=(
            "This message may describe an emergency. Contact local emergency services now; "
            "do not wait for a portal response."
            if consultation.is_red_flag_override else None
        ),
    )


def resolve_consultation(
    db: Session, consultation_id: str, *, for_update: bool = False
) -> Optional[Consultation]:
    """Find a consultation by exact ID only, optionally locking the row."""
    query = db.query(Consultation).filter(Consultation.id == consultation_id)
    if for_update:
        query = query.with_for_update()
    return query.first()


@router.get("/{consultation_id}/status", response_model=dict)
async def get_consultation_processing_status(
    consultation_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_current_principal),
) -> dict:
    """
    Lightweight processing status endpoint for both patients (own consultations)
    and clinicians, exposing zero draft text or internal clinical scores.
    """
    row = resolve_consultation(db, consultation_id)
    if not row:
        raise HTTPException(status_code=404, detail="Consultation not found")
    authorize_patient(principal, row.patient_id)
    public_thread = row.thread_status
    if not principal.is_clinician and row.thread_status not in ("delivered", "rejected"):
        public_thread = "processing" if row.thread_status == "processing" else "pending_review"
    return {
        "consultation_id": row.id,
        "patient_id": row.patient_id,
        "thread_status": public_thread,
        "validation_status": row.validation_status if principal.is_clinician else None,
        "is_processing": row.thread_status == "processing",
        "has_draft": bool(row.ai_draft_json is not None) if principal.is_clinician else False,
        "is_red_flag_override": bool(row.is_red_flag_override),
    }


@router.get("/{consultation_id}", response_model=dict)
async def get_consultation(
    consultation_id: str,
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
    ehr_db: Session = Depends(get_ehr_db),
) -> dict:
    """
    Retrieve a single clinical consultation record by ID (clinician view).
    Requires a server-verified clinician principal.
    Patients must access their responses via /api/patient/{patient_id}/consultations/{id}.
    """
    row = resolve_consultation(db, consultation_id)
    if not row:
        raise HTTPException(status_code=404, detail="Consultation not found")

    ehr_session = ehr_db if isinstance(ehr_db, Session) else db
    kb_chunks = list(row.kb_chunks_json or [])
    doc_ids = list({c.get("doc_id") for c in kb_chunks if isinstance(c, dict) and c.get("doc_id")})
    if doc_ids:
        try:
            kb_docs = {
                d.doc_id: d
                for d in ehr_session.query(KBDocument).filter(KBDocument.doc_id.in_(doc_ids)).all()
            }
            enriched = []
            for chunk in kb_chunks:
                c = dict(chunk)
                meta = kb_docs.get(c.get("doc_id", ""))
                if meta:
                    c.setdefault("license", meta.license)
                    c.setdefault("sha256", meta.sha256)
                    c.setdefault("topic", meta.topic)
                    c.setdefault("retrieved_at", str(meta.retrieved_at))
                enriched.append(c)
            kb_chunks = enriched
        except Exception:
            pass

    return {
        "id": row.id,
        "patient_id": row.patient_id,
        "query_text": row.query_text,
        "intent": row.intent,
        "urgency_final": row.urgency_final,
        "validation_status": row.validation_status,
        "thread_status": row.thread_status,
        "is_high_priority": row.is_high_priority,
        "is_red_flag_override": row.is_red_flag_override,
        "ai_draft": row.ai_draft_json,
        "ehr_chunks": row.ehr_chunks_json or [],
        "kb_chunks": kb_chunks,
        "patient_ehr_mismatch_flag": row.patient_ehr_mismatch_flag,
        "missing_context_flag": row.missing_context_flag,
        "skip_reason": row.skip_reason,
        "faithfulness_details": row.faithfulness_details,
        "faithfulness_score": row.faithfulness_score,
        "citation_entailment_score": row.citation_entailment_score,
        "claim_support_json": getattr(row, "claim_support_json", None),
        "claim_support_score": getattr(row, "claim_support_score", None),
        "ablation_arm": row.ablation_arm,
        "llm_model": row.llm_model,
        "generation_latency_ms": row.generation_latency_ms,
        "doctor_action": row.doctor_action,
        "reject_reason": row.reject_reason,
        "final_response": row.final_response,
        "consultation_edit_weight": row.consultation_edit_weight,
        "edit_categories": row.edit_categories_json,
        "edit_distance_chars": row.edit_distance_chars,
        "edit_distance_words": row.edit_distance_words,
        "edr_char": row.edr_char,
        "edr_word": row.edr_word,
        "is_eval": row.is_eval,
        "doctor_review_seconds": row.doctor_review_seconds,
        "doctor_reviewed_at": _iso_utc(row.doctor_reviewed_at),
        "delivered_at": _iso_utc(row.delivered_at),
        "approval_version": int(getattr(row, "approval_version", 1) or 1),
        "created_at": _iso_utc(row.created_at),
    }


@router.post("/{consultation_id}/review", response_model=DoctorReviewResponse)
async def submit_doctor_review(
    consultation_id: str,
    req: DoctorReviewRequest,
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
) -> DoctorReviewResponse:
    """
    Submit clinician review for a consultation (B5 / S9 review tracking).

    - Validates doctor action (approved, edited, rejected).
    - Enforces all 12 edit categories.
    - Computes Levenshtein char/word distances and EDR ratios.
    - Computes weighted edit burden score W_k = Σ w_i * c_{k,i}.
    - Transitions thread_status to 'approved' or 'rejected'.
    - Updates consultation record in PostgreSQL for audit and D6 edit memory.
    """
    action_raw = req.doctor_action.lower().strip()
    action_map = {
        "approve": "approved",
        "approved": "approved",
        "edit": "edited",
        "edited": "edited",
        "reject": "rejected",
        "rejected": "rejected",
    }
    if action_raw not in action_map:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid doctor_action '{req.doctor_action}'. Must be one of ('approved', 'edited', 'rejected')",
        )
    canonical_action = action_map[action_raw]
    row = resolve_consultation(db, consultation_id, for_update=True)
    if not row:
        raise HTTPException(status_code=404, detail="Consultation not found")
    if row.thread_status != "awaiting_doctor" or row.doctor_action is not None:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Consultation cannot be reviewed from state '{row.thread_status}'",
        )

    # A firm red-flag is an emergency routing decision, not an ordinary draft
    # awaiting approval.  Until a separately designed emergency-resolution
    # workflow exists, fail closed rather than allowing approve/edit to replace
    # the patient-facing emergency guidance.  Rejection remains available so a
    # clinician can close an incorrectly flagged item without releasing text.
    if (
        getattr(row, "is_red_flag_override", False) is True
        and canonical_action in ("approved", "edited")
    ):
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "Red-flag consultations cannot use the ordinary approval workflow; "
                "emergency guidance remains active"
            ),
        )

    # Extract draft text
    draft_text = ""
    if row.ai_draft_json and isinstance(row.ai_draft_json, dict):
        sentences = row.ai_draft_json.get("sentences", [])
        draft_text = " ".join(s.get("text", "") for s in sentences if isinstance(s, dict))

    final_response = req.final_response
    if final_response is None:
        if canonical_action in ("approved", "edited"):
            final_response = draft_text
    if canonical_action in ("approved", "edited") and not (final_response or "").strip():
        db.rollback()
        raise HTTPException(status_code=422, detail="Approved response cannot be empty")

    # Populate all 12 edit categories
    cats = {k: int(bool((req.edit_categories or {}).get(k, 0))) for k in EDIT_CATEGORIES_TEMPLATE}
    if not any(cats.values()):
        if canonical_action == "approved" or (draft_text and final_response == draft_text):
            cats["no_change"] = 1

    weight = compute_consultation_edit_weight(cats)
    distances = compute_edit_distances(draft_text, final_response or "")

    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    row.doctor_action = canonical_action
    row.reject_reason = req.reject_reason
    row.final_response = final_response if canonical_action != "rejected" else None
    row.edit_categories_json = cats
    row.consultation_edit_weight = weight
    row.doctor_review_seconds = req.doctor_review_seconds
    row.doctor_reviewed_at = now
    row.thread_status = "rejected" if canonical_action == "rejected" else "approved"
    row.edit_distance_chars = distances["edit_distance_chars"]
    row.edit_distance_words = distances["edit_distance_words"]
    row.edr_char = distances["edr_char"]
    row.edr_word = distances["edr_word"]
    row.approval_version = int(getattr(row, "approval_version", 0) or 0) + 1
    row.approved_content_hash = (
        _content_hash(final_response) if canonical_action != "rejected" and final_response else None
    )

    if req.claim_support_judgments:
        allowed_judgments = {"supported", "partially_supported", "unsupported"}
        cleaned_judgments = []
        for item in req.claim_support_judgments:
            if not isinstance(item, dict):
                continue
            j = str(item.get("judgment", "")).strip().lower()
            if j in allowed_judgments:
                cleaned_judgments.append({
                    "sentence_index": int(item.get("sentence_index", len(cleaned_judgments))),
                    "judgment": j,
                    "note": str(item.get("note", "")).strip() or None,
                })
        if cleaned_judgments:
            row.claim_support_json = cleaned_judgments
            supported_count = sum(1 for item in cleaned_judgments if item["judgment"] == "supported")
            row.claim_support_score = round(supported_count / len(cleaned_judgments), 4)

    db.commit()
    db.refresh(row)

    return DoctorReviewResponse(
        consultation_id=row.id,
        doctor_action=row.doctor_action,
        thread_status=row.thread_status,
        final_response=row.final_response,
        edit_categories=row.edit_categories_json or cats,
        consultation_edit_weight=row.consultation_edit_weight or 0.0,
        edit_distance_chars=row.edit_distance_chars,
        edit_distance_words=row.edit_distance_words,
        edr_char=row.edr_char,
        edr_word=row.edr_word,
        doctor_reviewed_at=_iso_utc(row.doctor_reviewed_at) or str(row.doctor_reviewed_at),
        approval_version=int(getattr(row, "approval_version", 1) or 1),
        claim_support_score=getattr(row, "claim_support_score", None),
        claim_support_json=getattr(row, "claim_support_json", None),
    )


@router.post("/{consultation_id}/reopen", response_model=dict)
async def reopen_approved_consultation(
    consultation_id: str,
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """
    Invalidate an unreleased approval ('approved' -> 'awaiting_doctor') so a
    clinician can edit and re-approve before portal delivery.
    """
    row = resolve_consultation(db, consultation_id, for_update=True)
    if not row:
        raise HTTPException(status_code=404, detail="Consultation not found")
    if row.thread_status != "approved":
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Only unreleased approved consultations can be reopened (current state: '{row.thread_status}')",
        )
    row.thread_status = "awaiting_doctor"
    row.doctor_action = None
    row.approved_content_hash = None
    row.approval_version = int(getattr(row, "approval_version", 1) or 1) + 1
    row.updated_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    db.commit()
    db.refresh(row)
    return {
        "consultation_id": row.id,
        "thread_status": row.thread_status,
        "approval_version": int(row.approval_version),
    }


@router.post("/{consultation_id}/deliver", response_model=DeliveryResponse)
async def deliver_consultation(
    consultation_id: str,
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
    expected_version: Optional[int] = Query(None, description="Optional optimistic approval version guard"),
) -> DeliveryResponse:
    """
    Release a doctor-approved response in the patient portal (P10).

    - Verifies that thread_status is 'approved'.
    - Sanitizes final_response by stripping internal tokens, citations, context markers, and code blocks.
    - Records delivered_at as portal release time. It does not claim an external
      notification provider confirmed delivery.
    - Transitions thread_status to 'delivered'.
    """
    row = resolve_consultation(db, consultation_id, for_update=True)
    if not row:
        raise HTTPException(status_code=404, detail="Consultation not found")

    # Defense in depth for rows approved before the review guard existed.
    # Ordinary delivery must never replace emergency guidance for a red flag.
    if getattr(row, "is_red_flag_override", False) is True:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "Red-flag consultations cannot be released through the ordinary "
                "delivery workflow; emergency guidance remains active"
            ),
        )

    if row.thread_status == "delivered" and row.delivered_at and row.final_response:
        return DeliveryResponse(
            consultation_id=row.id,
            patient_id=row.patient_id,
            thread_status="delivered",
            final_response=row.final_response,
            delivered_at=str(row.delivered_at),
            approval_version=int(getattr(row, "approval_version", 1) or 1),
        )

    if row.thread_status != "approved" or row.doctor_action not in ("approved", "edited"):
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Consultation cannot be delivered from state '{row.thread_status}'.",
        )

    current_version = int(getattr(row, "approval_version", 1) or 1)
    if isinstance(expected_version, int) and expected_version != current_version:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Stale approval version {expected_version}; current version is {current_version}.",
        )

    if isinstance(row.approved_content_hash, str) and row.approved_content_hash and _content_hash(row.final_response or "") != row.approved_content_hash:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Approved response integrity mismatch; fresh clinician approval required.",
        )

    clean_text = sanitize_delivery_text(row.final_response or "")
    if not clean_text:
        raise HTTPException(status_code=400, detail="Cannot deliver empty consultation response")

    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    row.final_response = clean_text
    row.approved_content_hash = _content_hash(clean_text)
    row.delivered_at = now
    row.thread_status = "delivered"

    db.commit()
    db.refresh(row)

    return DeliveryResponse(
        consultation_id=row.id,
        patient_id=row.patient_id,
        thread_status=row.thread_status,
        final_response=row.final_response,
        delivered_at=str(row.delivered_at),
        approval_version=int(getattr(row, "approval_version", 1) or 1),
    )
