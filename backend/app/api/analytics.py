"""
D:\\CarePilotAI\\backend\\app\\api\\analytics.py

Live operational and evaluation analytics endpoints backed by PostgreSQL.
"""
from __future__ import annotations

import json
from pathlib import Path
from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.auth import Principal, require_clinician
from backend.app.core.settings import settings
from backend.app.db.session import get_db, get_ehr_db
from backend.app.pipeline.calibrate_nli import (
    calibrate_thresholds,
    load_calibrated_thresholds,
    load_clinician_reviewed_samples_from_db,
    write_calibration_manifest,
)
from backend.app.pipeline.validate import get_effective_nli_thresholds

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


@router.get("/nli-calibration")
def get_nli_calibration_status(
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Return active NLI validation thresholds, calibration manifest provenance, and sample readiness."""
    samples = load_clinician_reviewed_samples_from_db(db)
    active_thresholds = get_effective_nli_thresholds()
    manifest_path = Path(settings.nli_calibration_manifest_path)
    if not manifest_path.is_absolute():
        manifest_path = Path(__file__).resolve().parents[3] / manifest_path
    manifest_data = None
    if manifest_path.exists():
        try:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest_data = None
    calibrated_loaded = load_calibrated_thresholds(settings.nli_calibration_manifest_path) is not None
    return {
        "active_thresholds": active_thresholds,
        "source": "calibrated_manifest" if calibrated_loaded else "d006_dev_n15",
        "calibrated_manifest_active": calibrated_loaded,
        "clinician_reviewed_samples": len(samples),
        "min_samples_required": settings.nli_calibration_min_samples,
        "min_kappa_required": settings.nli_calibration_min_kappa,
        "latest_manifest": manifest_data,
    }


@router.post("/nli-calibration/evaluate")
def run_nli_calibration_evaluation(
    persist_if_passed: bool = Query(default=True),
    allow_provisional: bool = Query(default=False),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_clinician),
) -> dict:
    """Evaluate formal NLI calibration over live clinician-reviewed consultations."""
    samples = load_clinician_reviewed_samples_from_db(db)
    report = calibrate_thresholds(
        samples,
        coverage_threshold=settings.faithfulness_threshold,
        current_pass=settings.nli_pass_threshold,
        current_warn=settings.nli_warn_threshold,
        current_contradiction_ceiling=settings.contradiction_ceiling,
        min_samples=settings.nli_calibration_min_samples,
        min_kappa=settings.nli_calibration_min_kappa,
        allow_provisional=allow_provisional,
    )
    manifest_written = None
    if persist_if_passed and (report["gate_passed"] or allow_provisional):
        manifest_written = str(
            write_calibration_manifest(report, Path(settings.nli_calibration_manifest_path))
        )
    return {**report, "manifest_path": manifest_written}
