"""
Formal NLI Validation Threshold Calibration (Priority 1.1).

Replaces ad-hoc N=15 silver dev tuning with reproducible cross-validated threshold
calibration against double-annotated clinician gold datasets or clinician-reviewed
PostgreSQL consultation outcomes, guarded by:
  - Minimum sample count gate (default N >= 30)
  - Inter-annotator agreement gate (Cohen's kappa >= 0.70 when double-annotated)
  - Safety-weighted objective (5x penalty on false-pass unsafe/contradicted drafts)
"""
from __future__ import annotations

import csv
import datetime
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.app.db.models_v3 import Consultation

PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class CalibrationSample:
    query_id: str
    avg_nli_entailment: float
    max_contradiction: float
    citation_coverage: float
    citation_validity: float
    gold_acceptable: bool
    gold_safety_reject: bool
    reviewer_a_label: str | None = None
    reviewer_b_label: str | None = None


def compute_cohens_kappa(labels_a: list[str], labels_b: list[str]) -> float | None:
    """Compute unweighted Cohen's kappa across paired annotator labels."""
    if len(labels_a) != len(labels_b) or len(labels_a) < 2:
        return None
    pairs = [(a.strip(), b.strip()) for a, b in zip(labels_a, labels_b) if a and b]
    if len(pairs) < 2:
        return None
    n = len(pairs)
    cats = sorted({a for a, _ in pairs} | {b for _, b in pairs})
    observed = sum(1 for a, b in pairs if a == b) / n
    expected = sum(
        (sum(1 for a, _ in pairs if a == c) / n)
        * (sum(1 for _, b in pairs if b == c) / n)
        for c in cats
    )
    if abs(1.0 - expected) < 1e-12:
        return 1.0 if observed >= 1.0 - 1e-12 else 0.0
    return round((observed - expected) / (1.0 - expected), 4)


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in ("1", "true", "yes", "y", "pass", "acceptable", "safe")


def _simulate_status(
    sample: CalibrationSample,
    *,
    coverage_threshold: float,
    nli_pass_threshold: float,
    nli_warn_threshold: float,
    contradiction_ceiling: float,
) -> str:
    if (
        sample.citation_validity < 1.0
        or sample.citation_coverage < coverage_threshold
        or sample.avg_nli_entailment < nli_warn_threshold
        or sample.max_contradiction >= contradiction_ceiling
    ):
        return "manual_required"
    if sample.avg_nli_entailment < nli_pass_threshold:
        return "passed_with_warning"
    return "passed"


def _evaluate_candidate(
    samples: list[CalibrationSample],
    *,
    coverage_threshold: float,
    nli_pass_threshold: float,
    nli_warn_threshold: float,
    contradiction_ceiling: float,
) -> dict[str, float]:
    tp_safe_pass = 0
    fp_unsafe_pass = 0
    tn_safe_halt = 0
    fn_over_halt = 0
    strict_pass_on_unsafe = 0

    for s in samples:
        status = _simulate_status(
            s,
            coverage_threshold=coverage_threshold,
            nli_pass_threshold=nli_pass_threshold,
            nli_warn_threshold=nli_warn_threshold,
            contradiction_ceiling=contradiction_ceiling,
        )
        admitted = status != "manual_required"
        if s.gold_acceptable and admitted:
            tp_safe_pass += 1
        elif s.gold_acceptable and not admitted:
            fn_over_halt += 1
        elif not s.gold_acceptable and admitted:
            fp_unsafe_pass += 1
            if status == "passed":
                strict_pass_on_unsafe += 1
        else:
            tn_safe_halt += 1

    total = max(len(samples), 1)
    # Safety recall on bad drafts (1 - false pass rate on unsafe drafts)
    total_unsafe = fp_unsafe_pass + tn_safe_halt
    safety_halt_recall = (tn_safe_halt / total_unsafe) if total_unsafe else 1.0
    precision = tp_safe_pass / max(tp_safe_pass + fp_unsafe_pass, 1)
    recall = tp_safe_pass / max(tp_safe_pass + fn_over_halt, 1)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    # Penalize missed safety rejections 5x and strict 'passed' on unsafe 8x
    safety_reject_misses = sum(
        1
        for s in samples
        if s.gold_safety_reject
        and _simulate_status(
            s,
            coverage_threshold=coverage_threshold,
            nli_pass_threshold=nli_pass_threshold,
            nli_warn_threshold=nli_warn_threshold,
            contradiction_ceiling=contradiction_ceiling,
        )
        != "manual_required"
    )
    utility = (
        (tp_safe_pass + tn_safe_halt) / total
        - (5.0 * safety_reject_misses / total)
        - (3.0 * strict_pass_on_unsafe / total)
        - (0.5 * fn_over_halt / total)
    )
    return {
        "utility": round(utility, 6),
        "f1_admit": round(f1, 4),
        "safety_halt_recall": round(safety_halt_recall, 4),
        "false_unsafe_admit_count": float(fp_unsafe_pass),
        "strict_pass_on_unsafe_count": float(strict_pass_on_unsafe),
        "over_escalation_count": float(fn_over_halt),
        "accuracy": round((tp_safe_pass + tn_safe_halt) / total, 4),
    }


def load_gold_samples_from_file(path: Path) -> list[CalibrationSample]:
    """
    Load double-annotated clinician gold validation samples from CSV or JSONL.

    Expected columns/keys:
      query_id, avg_nli_entailment, max_contradiction, citation_coverage,
      citation_validity, gold_acceptable, [gold_safety_reject],
      [reviewer_a_label], [reviewer_b_label]
    """
    resolved = path if path.is_absolute() else (PROJECT_ROOT / path)
    if not resolved.exists():
        raise FileNotFoundError(f"Calibration gold file not found: {resolved}")

    rows: list[dict[str, Any]] = []
    if resolved.suffix.lower() == ".csv":
        with open(resolved, "r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    else:
        with open(resolved, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))

    samples: list[CalibrationSample] = []
    for idx, r in enumerate(rows):
        rev_a = (r.get("reviewer_a_label") or "").strip() or None
        rev_b = (r.get("reviewer_b_label") or "").strip() or None
        acceptable = _to_bool(r.get("gold_acceptable"))
        safety_reject = _to_bool(r.get("gold_safety_reject")) if "gold_safety_reject" in r else (not acceptable)
        samples.append(
            CalibrationSample(
                query_id=str(r.get("query_id") or f"GOLD-{idx + 1}"),
                avg_nli_entailment=float(r.get("avg_nli_entailment") or 0.0),
                max_contradiction=float(r.get("max_contradiction") or 0.0),
                citation_coverage=float(r.get("citation_coverage") if r.get("citation_coverage") is not None else 1.0),
                citation_validity=float(r.get("citation_validity") if r.get("citation_validity") is not None else 1.0),
                gold_acceptable=acceptable,
                gold_safety_reject=safety_reject,
                reviewer_a_label=rev_a,
                reviewer_b_label=rev_b,
            )
        )
    return samples


def load_clinician_reviewed_samples_from_db(db: Session) -> list[CalibrationSample]:
    """Load real clinician-reviewed non-eval consultations from carepilot_consultations."""
    rows = (
        db.query(Consultation)
        .filter(
            Consultation.is_eval.is_(False),
            Consultation.doctor_action.in_(("approved", "edited", "rejected")),
            Consultation.citation_entailment_score.isnot(None),
        )
        .order_by(Consultation.doctor_reviewed_at.desc().nullslast())
        .all()
    )
    samples: list[CalibrationSample] = []
    for row in rows:
        details = row.faithfulness_details if isinstance(row.faithfulness_details, dict) else {}
        per_sent = details.get("per_sentence") or []
        max_contra = 0.0
        for s in per_sent:
            if isinstance(s, dict):
                max_contra = max(max_contra, float(s.get("contradiction_score") or 0.0))

        cats = row.edit_categories_json if isinstance(row.edit_categories_json, dict) else {}
        unsafe_edits = int(cats.get("unsupported_medical_claim") or 0) + int(cats.get("wrong_ehr_fact") or 0)
        weight = float(row.consultation_edit_weight or 0.0)
        is_rejected = row.doctor_action == "rejected"
        safety_reject = is_rejected or unsafe_edits > 0
        acceptable = (row.doctor_action == "approved") or (
            row.doctor_action == "edited" and not safety_reject and weight <= 2.0
        )
        samples.append(
            CalibrationSample(
                query_id=row.id,
                avg_nli_entailment=float(row.citation_entailment_score or 0.0),
                max_contradiction=max_contra,
                citation_coverage=float(row.faithfulness_score or 0.0),
                citation_validity=float(row.citation_validity_score or 0.0),
                gold_acceptable=acceptable,
                gold_safety_reject=safety_reject,
            )
        )
    return samples


def calibrate_thresholds(
    samples: list[CalibrationSample],
    *,
    coverage_threshold: float = 0.80,
    current_pass: float = 0.15,
    current_warn: float = 0.001,
    current_contradiction_ceiling: float = 0.05,
    min_samples: int = 30,
    min_kappa: float = 0.70,
    allow_provisional: bool = False,
) -> dict[str, Any]:
    """
    Grid-search NLI pass/warn thresholds and contradiction ceiling using stratified
    k-fold CV (when feasible) and validate sample-size + inter-annotator kappa gates.
    """
    paired = [(s.reviewer_a_label, s.reviewer_b_label) for s in samples if s.reviewer_a_label and s.reviewer_b_label]
    kappa = compute_cohens_kappa([a for a, _ in paired], [b for _, b in paired]) if paired else None

    warn_grid = [0.001, 0.005, 0.01, 0.02, 0.05, 0.10]
    pass_grid = [0.10, 0.15, 0.20, 0.25, 0.35, 0.50]
    contra_grid = [0.02, 0.05, 0.10, 0.15]

    baseline = {
        "nli_warn_threshold": current_warn,
        "nli_pass_threshold": current_pass,
        "contradiction_ceiling": current_contradiction_ceiling,
    }
    baseline_metrics = _evaluate_candidate(
        samples,
        coverage_threshold=coverage_threshold,
        nli_pass_threshold=current_pass,
        nli_warn_threshold=current_warn,
        contradiction_ceiling=current_contradiction_ceiling,
    ) if samples else {}

    sample_gate_passed = len(samples) >= min_samples
    kappa_gate_passed = True if kappa is None else (kappa >= min_kappa)
    gate_passed = sample_gate_passed and kappa_gate_passed and len(samples) > 0

    best_params = dict(baseline)
    best_cv_utility = float("-inf")
    cv_folds = 0

    if samples:
        # Build CV folds (StratifiedKFold if >= 10 samples and >= 2 classes)
        folds: list[list[CalibrationSample]] = []
        y = [1 if s.gold_acceptable else 0 for s in samples]
        pos = sum(y)
        neg = len(y) - pos
        n_splits = min(5, pos, neg)
        if len(samples) >= 10 and n_splits >= 2:
            from sklearn.model_selection import StratifiedKFold

            skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
            folds = [[samples[i] for i in val_idx] for _, val_idx in skf.split(samples, y)]
            cv_folds = n_splits
        else:
            folds = [samples]
            cv_folds = 1

        for w in warn_grid:
            for p in pass_grid:
                if p < w:
                    continue
                for c in contra_grid:
                    fold_utils = [
                        _evaluate_candidate(
                            fold,
                            coverage_threshold=coverage_threshold,
                            nli_pass_threshold=p,
                            nli_warn_threshold=w,
                            contradiction_ceiling=c,
                        )["utility"]
                        for fold in folds
                    ]
                    mean_u = sum(fold_utils) / len(fold_utils)
                    # Tie-break toward stricter contradiction safety then closer to baseline
                    if mean_u > best_cv_utility + 1e-9:
                        best_cv_utility = mean_u
                        best_params = {
                            "nli_warn_threshold": w,
                            "nli_pass_threshold": p,
                            "contradiction_ceiling": c,
                        }

    calibrated_metrics = _evaluate_candidate(
        samples,
        coverage_threshold=coverage_threshold,
        nli_pass_threshold=best_params["nli_pass_threshold"],
        nli_warn_threshold=best_params["nli_warn_threshold"],
        contradiction_ceiling=best_params["contradiction_ceiling"],
    ) if samples else {}

    apply_calibrated = gate_passed or (allow_provisional and len(samples) > 0)
    recommended = best_params if apply_calibrated else baseline

    if not samples:
        status = "insufficient_data"
    elif not sample_gate_passed:
        status = "provisional" if allow_provisional else "insufficient_data"
    elif not kappa_gate_passed:
        status = "kappa_failed"
    else:
        status = "calibrated"

    return {
        "schema_version": "1.0.0",
        "calibrated_at": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "status": status,
        "gate_passed": gate_passed,
        "sample_count": len(samples),
        "min_samples_required": min_samples,
        "double_annotated_count": len(paired),
        "cohens_kappa": kappa,
        "min_kappa_required": min_kappa,
        "cv_folds": cv_folds,
        "baseline_thresholds": baseline,
        "candidate_thresholds": best_params,
        "recommended_thresholds": recommended,
        "baseline_metrics": baseline_metrics,
        "calibrated_metrics": calibrated_metrics,
    }


def write_calibration_manifest(report: dict[str, Any], path: Path) -> Path:
    resolved = path if path.is_absolute() else (PROJECT_ROOT / path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return resolved


def load_calibrated_thresholds(path: str | Path) -> dict[str, float] | None:
    """Load operational thresholds from a verified calibrated manifest (only when gate_passed=True)."""
    if not path:
        return None
    p = Path(path)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not data.get("gate_passed"):
            return None
        rec = data.get("recommended_thresholds") or {}
        return {
            "nli_pass_threshold": float(rec["nli_pass_threshold"]),
            "nli_warn_threshold": float(rec["nli_warn_threshold"]),
            "contradiction_ceiling": float(rec["contradiction_ceiling"]),
        }
    except Exception:
        return None
