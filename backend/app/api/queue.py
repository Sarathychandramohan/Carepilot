"""
D:\\CarePilotAI\\backend\\app\\api\\queue.py

GET /api/queue — Doctor queue feed.
GET /api/queue/stats — Aggregate queue statistics.

Returns consultations awaiting doctor review, ordered by priority and creation time.
Supports filtering by ablation_arm for research stratification.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, text
from sqlalchemy.orm import Session

from backend.app.db.models_v3 import Consultation, ConsultationReply, Patient
from backend.app.db.session import get_db, get_ehr_db
from backend.app.core.auth import Principal, require_clinician

router = APIRouter(prefix="/api/queue", tags=["Pillar B — Doctor Queue"])


@router.get("", response_model=list[dict])
async def get_queue(
    ablation_arm: Optional[str] = Query(None, description="Filter by ablation arm"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
    status: str = Query(
        "awaiting_doctor",
        description="Thread status filter: awaiting_doctor | approved | delivered | rejected | all",
    ),
    ehr_db: Session = Depends(get_ehr_db),
) -> list[dict]:
    """
    Returns clinical consultations filtered by status (default: awaiting_doctor).

    Ordering: 3-tier urgency hierarchy (urgent > soon > routine),
    then FIFO by creation time ascending for pending items or newest first for completed.
    Excludes evaluation queries (is_eval == False).
    """
    allowed_statuses = {"awaiting_doctor", "approved", "delivered", "rejected", "all"}
    raw_status = status if isinstance(status, str) else "awaiting_doctor"
    normalized_status = (raw_status or "awaiting_doctor").strip().lower()
    if normalized_status not in allowed_statuses:
        raise HTTPException(status_code=422, detail=f"Invalid status filter '{status}'")

    filters = [Consultation.is_eval == False]
    if normalized_status == "awaiting_doctor":
        filters.append(Consultation.thread_status.in_(["awaiting_doctor", "processing"]))
    elif normalized_status != "all":
        filters.append(Consultation.thread_status == normalized_status)
    if ablation_arm:
        filters.append(Consultation.ablation_arm == ablation_arm)
    q = db.query(Consultation).filter(*filters)

    # 3-tier urgency order (urgent=0, soon=1, routine=2), then FIFO for pending or recent first
    urgency_order = case(
        (Consultation.urgency_final == "urgent", 0),
        (Consultation.urgency_final == "soon", 1),
        else_=2,
    )
    time_order = (
        Consultation.created_at.asc()
        if normalized_status == "awaiting_doctor"
        else Consultation.updated_at.desc()
    )

    rows = (
        q.order_by(
            urgency_order,
            time_order,
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

    patient_ids = list({r.patient_id for r in rows if getattr(r, "patient_id", None)})
    consult_ids = [r.id for r in rows]
    patient_name_map = {}
    reply_count_map: dict[str, int] = {}
    ehr_session = ehr_db if isinstance(ehr_db, Session) else db
    if patient_ids:
        try:
            p_rows = ehr_session.query(Patient).filter(Patient.id.in_(patient_ids)).all()
            patient_name_map = {
                p.id: f"{p.first_name} {p.last_name}".strip()
                for p in p_rows if getattr(p, "id", None)
            }
        except Exception:
            patient_name_map = {}
    if consult_ids:
        try:
            rc_rows = (
                db.query(ConsultationReply.consultation_id, func.count(ConsultationReply.id))
                .filter(ConsultationReply.consultation_id.in_(consult_ids))
                .group_by(ConsultationReply.consultation_id)
                .all()
            )
            reply_count_map = {cid: int(cnt) for cid, cnt in rc_rows}
        except Exception:
            reply_count_map = {}

    results = []
    for r in rows:
        p_name = patient_name_map.get(r.patient_id)
        alert_reason = None
        if r.is_red_flag_override:
            alert_reason = "Emergency Red-Flag Override"
            if r.redflag_category:
                alert_reason += f" ({r.redflag_category.replace('_', ' ').title()})"
        elif r.urgency_final == "urgent" or r.is_high_priority:
            alert_reason = "Urgent Acuity Triage"

        extra_replies = reply_count_map.get(r.id, 0)
        turn_count = 1 + extra_replies + (1 if r.final_response else 0)
        results.append({
            "id": r.id,
            "patient_id": r.patient_id,
            "patient_name": p_name,
            "query_text": r.query_text,
            "intent": r.intent,
            "urgency_final": r.urgency_final,
            "is_high_priority": r.is_high_priority,
            "is_red_flag_override": r.is_red_flag_override,
            "validation_status": r.validation_status,
            "thread_status": r.thread_status,
            "doctor_action": r.doctor_action,
            "has_draft": r.ai_draft_json is not None,
            "faithfulness_score": r.faithfulness_score,
            "ablation_arm": r.ablation_arm,
            "patient_ehr_mismatch_flag": getattr(r, "patient_ehr_mismatch_flag", None),
            "missing_context_flag": getattr(r, "missing_context_flag", None),
            "alert_reason": alert_reason,
            "turn_count": turn_count,
            "created_at": str(r.created_at),
            "updated_at": str(r.updated_at),
        })

    return results


@router.get("/stats", response_model=dict)
async def get_queue_stats(
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """
    Aggregate queue statistics — total pending, high priority count,
    breakdown by validation_status and ablation_arm.
    Supports T1–T8 metric monitoring.
    """
    result = db.execute(
        text("""
            SELECT
                COUNT(*)                                               AS total_pending,
                SUM(CASE WHEN thread_status = 'processing' THEN 1 ELSE 0 END) AS processing_count,
                SUM(CASE WHEN is_high_priority THEN 1 ELSE 0 END)     AS high_priority,
                SUM(CASE WHEN is_red_flag_override THEN 1 ELSE 0 END) AS red_flag_overrides,
                SUM(CASE WHEN ai_draft_json IS NOT NULL THEN 1 ELSE 0 END) AS has_draft,
                SUM(CASE WHEN validation_status = 'passed' THEN 1 ELSE 0 END)                   AS status_passed,
                SUM(CASE WHEN validation_status = 'passed_with_warning' THEN 1 ELSE 0 END)      AS status_warning,
                SUM(CASE WHEN validation_status = 'passed_with_outlier_caveat' THEN 1 ELSE 0 END) AS status_outlier_caveat,
                SUM(CASE WHEN validation_status = 'manual_required' THEN 1 ELSE 0 END)          AS status_manual
            FROM consultations
            WHERE thread_status IN ('awaiting_doctor', 'processing') AND is_eval = FALSE
        """)
    ).fetchone()

    arm_rows = db.execute(
        text("""
            SELECT ablation_arm, COUNT(*) AS count
            FROM consultations
            WHERE thread_status IN ('awaiting_doctor', 'processing') AND is_eval = FALSE
            GROUP BY ablation_arm
            ORDER BY count DESC
        """)
    ).fetchall()

    return {
        "total_pending": result.total_pending or 0,
        "processing_count": result.processing_count or 0,
        "high_priority": result.high_priority or 0,
        "red_flag_overrides": result.red_flag_overrides or 0,
        "has_draft": result.has_draft or 0,
        "by_validation_status": {
            "passed": result.status_passed or 0,
            "passed_with_warning": result.status_warning or 0,
            "passed_with_outlier_caveat": result.status_outlier_caveat or 0,
            "manual_required": result.status_manual or 0,
        },
        "by_ablation_arm": {r.ablation_arm or "unknown": r.count for r in arm_rows},
    }
