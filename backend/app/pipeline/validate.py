"""
D:\\CarePilotAI\\backend\\app\\pipeline\\validate.py

B5 — Faithfulness Validation
Pillar B, post-generation quality gate.

Two checks:
  B5a: Citation coverage  — fraction of sentences with valid, non-outlier-only citations
  B5b: NLI entailment     — cross-encoder/nli-deberta-v3-small per sentence
       (see docs/PILLAR_B_DECISIONS.md D-001 for model choice rationale)

Produces exactly 4 validation_status values:
  passed | passed_with_warning | passed_with_outlier_caveat | manual_required
"""
from __future__ import annotations

from dataclasses import dataclass

from backend.app.core.offline_artifacts import ArtifactIntegrityError, verify_model_snapshot
from backend.app.core.settings import settings
from backend.app.pipeline.retrieve_ehr import EHRChunk
from backend.app.pipeline.retrieve_kb import KBChunk
from backend.app.pipeline.generate import GeneratedDraft

# ---------------------------------------------------------------------------
# Tuned Validation Thresholds (Tuned on N=15 Dev Batch — see D-006)
# Tuned empirically on N=15 stratified silver queries with human review.
# Per Master Spec Section 7 / Pillar C Plan, final operational thresholds will
# be formally calibrated against Gold double-annotated clinician evaluations.
# ---------------------------------------------------------------------------
COVERAGE_THRESHOLD: float = 0.80     # Citation coverage floor
NLI_PASS_THRESHOLD: float = 0.15     # Tuned on N=15 dev batch (was provisional 0.50)
NLI_WARN_THRESHOLD: float = 0.001    # Tuned on N=15 dev batch (was provisional 0.30)
CONTRADICTION_CEILING: float = 0.05  # Intercepts hallucinated or contradicting sentences

# Lazy-loaded NLI model (cross-encoder/nli-deberta-v3-small)
# See docs/PILLAR_B_DECISIONS.md D-001
_NLI_MODEL = None


def get_effective_nli_thresholds() -> dict[str, float]:
    """Return gate-passed calibrated thresholds when present, else configured defaults."""
    from backend.app.pipeline.calibrate_nli import load_calibrated_thresholds

    calibrated = load_calibrated_thresholds(
        getattr(settings, "nli_calibration_manifest_path", "")
    )
    if calibrated:
        return calibrated
    return {
        "nli_pass_threshold": float(getattr(settings, "nli_pass_threshold", NLI_PASS_THRESHOLD)),
        "nli_warn_threshold": float(getattr(settings, "nli_warn_threshold", NLI_WARN_THRESHOLD)),
        "contradiction_ceiling": float(getattr(settings, "contradiction_ceiling", CONTRADICTION_CEILING)),
    }


def _get_nli_model():
    global _NLI_MODEL
    if _NLI_MODEL is None:
        model_path = verify_model_snapshot(
            "nli",
            configured_path=settings.nli_model_path,
            configured_identity=settings.nli_model,
            configured_revision=settings.nli_model_revision,
        )
        from sentence_transformers import CrossEncoder

        try:
            _NLI_MODEL = CrossEncoder(str(model_path), local_files_only=True)
        except Exception as exc:
            raise ArtifactIntegrityError("Approved local NLI snapshot could not be loaded") from exc
    return _NLI_MODEL


@dataclass
class ValidationResult:
    citation_coverage: float         # B5a: sentences with valid citations / total
    avg_nli_entailment: float        # B5b: average entailment score across sentences
    citation_validity: float         # fraction of cited IDs that actually exist
    has_outlier_only_sentence: bool  # True if any sentence cites only outlier chunks
    per_sentence: list[dict]         # per-sentence breakdown for faithfulness_details
    validation_status: str           # passed | passed_with_warning | passed_with_outlier_caveat | manual_required
    max_contradiction: float = 0.0   # Highest contradiction probability across sentences


def _build_citation_lookup(
    ehr_chunks: list[EHRChunk],
    kb_chunks: list[KBChunk],
) -> dict[str, dict]:
    """Build {citation_id → chunk_info} for fast lookup."""
    lookup: dict[str, dict] = {}
    for chunk in ehr_chunks:
        lookup[chunk.stable_eid] = {
            "text": chunk.display_value,
            "is_outlier": chunk.is_outlier,
            "source_type": chunk.source_type,
        }
    for chunk in kb_chunks:
        lookup[chunk.chunk_id] = {
            "text": chunk.text,
            "is_outlier": False,
            "source_type": "kb",
        }
    return lookup


def validate_draft(
    draft: GeneratedDraft,
    ehr_chunks: list[EHRChunk],
    kb_chunks: list[KBChunk],
    coverage_threshold: float = COVERAGE_THRESHOLD,
    nli_pass_threshold: float = NLI_PASS_THRESHOLD,
    nli_warn_threshold: float = NLI_WARN_THRESHOLD,
    contradiction_ceiling: float = CONTRADICTION_CEILING,
) -> ValidationResult:
    """
    Run B5a citation coverage + B5b NLI entailment and contradiction checks on a GeneratedDraft.

    Returns ValidationResult with exactly one of 4 validation_status values.
    """
    citation_lookup = _build_citation_lookup(ehr_chunks, kb_chunks)
    nli_model = _get_nli_model()

    total_sentences = len(draft.sentences)
    if total_sentences == 0:
        return ValidationResult(
            citation_coverage=0.0,
            avg_nli_entailment=0.0,
            citation_validity=0.0,
            has_outlier_only_sentence=False,
            per_sentence=[],
            validation_status="manual_required",
            max_contradiction=0.0,
        )

    per_sentence: list[dict] = []
    valid_citation_sentences = 0
    total_cited_ids = 0
    total_valid_ids = 0
    outlier_only_count = 0
    nli_scores: list[float] = []
    contra_scores: list[float] = []

    for sent in draft.sentences:
        cited_ids = sent.citations or []
        total_cited_ids += len(cited_ids)

        # ── B5a: Citation validity ─────────────────────────────────────────
        valid_ids = [cid for cid in cited_ids if cid in citation_lookup]
        total_valid_ids += len(valid_ids)

        # Outlier-only: ALL cited IDs resolve to outlier chunks
        all_outlier = bool(valid_ids) and all(
            citation_lookup[cid].get("is_outlier", False) for cid in valid_ids
        )
        if all_outlier:
            outlier_only_count += 1
            # Outlier-only citations count as ZERO valid citations for coverage
            has_valid_citation = False
        else:
            has_valid_citation = len(valid_ids) > 0

        if has_valid_citation:
            valid_citation_sentences += 1

        # ── B5b: NLI entailment & Contradiction ────────────────────────────
        # Only compute against non-outlier cited chunks
        non_outlier_ids = [
            cid for cid in valid_ids
            if not citation_lookup[cid].get("is_outlier", False)
        ]
        if non_outlier_ids:
            # Evaluate each cited passage individually so multi-chunk citations
            # are not truncated by the 512-token NLI window; take best entailment
            # and worst-case contradiction across all cited passages.
            pairs = [(citation_lookup[cid]["text"], sent.text) for cid in non_outlier_ids]
            # DeBERTa label order: [contradiction=0, entailment=1, neutral=2]
            scores = nli_model.predict(pairs, apply_softmax=True)
            contradiction_score = float(max(row[0] for row in scores))
            entailment_score = float(max(row[1] for row in scores))
        else:
            # No non-outlier citations → treat entailment as 0
            contradiction_score = 0.0
            entailment_score = 0.0

        nli_scores.append(entailment_score)
        contra_scores.append(contradiction_score)

        per_sentence.append({
            "text": sent.text[:120],
            "cited_ids": cited_ids,
            "valid_citation": has_valid_citation,
            "all_outlier": all_outlier,
            "entailment_score": round(entailment_score, 4),
            "contradiction_score": round(contradiction_score, 4),
        })

    citation_coverage = valid_citation_sentences / total_sentences
    avg_nli = sum(nli_scores) / len(nli_scores) if nli_scores else 0.0
    max_contra = max(contra_scores) if contra_scores else 0.0
    citation_validity = total_valid_ids / total_cited_ids if total_cited_ids > 0 else 0.0
    has_outlier_only = outlier_only_count > 0

    # ── Decision matrix — 4 possible statuses ─────────────────────────────
    # Zero-tolerance citation integrity: ANY fabricated/unresolved citation (< 1.0) halts draft
    # Contradiction ceiling: Any sentence contradicting evidence (>= 0.05) halts draft
    if (
        citation_validity < 1.0
        or citation_coverage < coverage_threshold
        or avg_nli < nli_warn_threshold
        or max_contra >= contradiction_ceiling
    ):
        status = "manual_required"
    elif has_outlier_only:
        status = "passed_with_outlier_caveat"
    elif avg_nli < nli_pass_threshold:
        status = "passed_with_warning"
    else:
        status = "passed"

    return ValidationResult(
        citation_coverage=round(citation_coverage, 4),
        avg_nli_entailment=round(avg_nli, 4),
        citation_validity=round(citation_validity, 4),
        has_outlier_only_sentence=has_outlier_only,
        per_sentence=per_sentence,
        validation_status=status,
        max_contradiction=round(max_contra, 4),
    )

