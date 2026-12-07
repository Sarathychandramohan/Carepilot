"""
D:\\CarePilotAI\\backend\\app\\api\\analytics.py

Live operational and evaluation analytics endpoints backed by PostgreSQL.
"""
from __future__ import annotations

import json
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.auth import Principal, require_clinician
from backend.app.db.session import get_db, get_ehr_db

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


@router.get("/summary")
def get_analytics_summary(
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Return real aggregate operational metrics from non-eval consultations."""
    row = db.execute(
        text("""
            SELECT
                COUNT(*)                                                     AS total_consultations,
                COUNT(*) FILTER (WHERE thread_status = 'awaiting_doctor')    AS awaiting_doctor,
                COUNT(*) FILTER (WHERE thread_status = 'approved')           AS approved,
                COUNT(*) FILTER (WHERE thread_status = 'delivered')          AS delivered,
                COUNT(*) FILTER (WHERE thread_status = 'rejected')           AS rejected,
                COUNT(*) FILTER (WHERE doctor_action = 'approved')           AS approved_no_edit,
                COUNT(*) FILTER (WHERE doctor_action = 'edited')             AS edited,
                COUNT(*) FILTER (WHERE is_red_flag_override IS TRUE)         AS red_flag_overrides,
                COUNT(*) FILTER (WHERE validation_status = 'manual_required') AS manual_required,
                AVG(faithfulness_score) FILTER (WHERE faithfulness_score IS NOT NULL) AS avg_faithfulness,
                AVG(citation_entailment_score) FILTER (WHERE citation_entailment_score IS NOT NULL) AS avg_entailment,
                AVG(generation_latency_ms) FILTER (WHERE generation_latency_ms IS NOT NULL) AS avg_latency_ms,
                AVG(consultation_edit_weight) FILTER (WHERE consultation_edit_weight IS NOT NULL) AS avg_edit_weight
            FROM consultations
            WHERE is_eval = FALSE
        """)
    ).fetchone()

    data = dict(row._mapping) if row else {}
    for float_key in ("avg_faithfulness", "avg_entailment", "avg_latency_ms", "avg_edit_weight"):
        if data.get(float_key) is not None:
            data[float_key] = round(float(data[float_key]), 4)
    return data


@router.get("/eval-runs")
def list_eval_runs(
    db: Session = Depends(get_ehr_db),
    _principal: Principal = Depends(require_clinician),
) -> list[dict]:
    """Return recorded evaluation runs ordered most-recent first."""
    rows = db.execute(
        text("""
            SELECT
                id,
                run_name,
                split,
                status,
                config,
                seed,
                kb_snapshot_id,
                started_at,
                finished_at
            FROM eval_runs
            ORDER BY id DESC
            LIMIT 25
        """)
    ).fetchall()
    results = []
    for r in rows:
        cfg = {}
        if r.config:
            try:
                cfg = json.loads(r.config)
            except Exception:
                cfg = {}
        results.append({
            "id": r.id,
            "run_name": r.run_name,
            "ablation_arm": cfg.get("ablation_config"),
            "split": r.split,
            "status": r.status,
            "seed": r.seed,
            "kb_snapshot_id": r.kb_snapshot_id,
            "started_at": str(r.started_at) if r.started_at else None,
            "finished_at": str(r.finished_at) if r.finished_at else None,
        })
    return results
