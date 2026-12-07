"""
D:\\CarePilotAI\\backend\\app\\pipeline\\classify.py

Runtime Intent and Urgency Classifier Module (S6 / P4)
Infers clinical intent and urgency acuity using pre-trained calibrated models.

Public API (Pillar B):
  classify_intent(query_text)               — always runs in every ablation arm
  classify_urgency(query_text, embedding)   — skipped in no_classifier arm only

Legacy wrapper (retained for train_classifiers.py, evaluate_classifiers_rq2.py):
  classify_query(query_text)                — calls both in sequence (unchanged API)

Routing Policy:
- If max P(intent) < tau_intent (0.45), route is 'unsupported' → manual_required
- Urgency predicts 'urgent' if P('urgent') >= tau_high (safety priority)
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from numpy import ndarray

from backend.app.core.offline_artifacts import (
    ArtifactIntegrityError,
    load_artifact_manifest,
    load_verified_pickle,
    verify_classifier_artifacts,
    verify_model_snapshot,
)
from backend.app.core.settings import settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = PROJECT_ROOT / "models"
INTENT_MODEL_PATH = MODELS_DIR / "intent_classifier.pkl"
URGENCY_MODEL_PATH = MODELS_DIR / "urgency_classifier.pkl"
EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"
DEFAULT_TAU_INTENT: float = 0.45


def validate_tau_intent(raw_val: Any) -> float | None:
    """
    Validates that raw_val is a finite numeric probability in the inclusive range [0.0, 1.0].
    Returns float value if valid, or None if invalid (including NaN, +/-inf, out of range, or unparseable).
    """
    if raw_val is None:
        return None
    try:
        val = float(raw_val)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(val) or not (0.0 <= val <= 1.0):
        return None
    return val

_EMBEDDER = None
_INTENT_DATA = None
_URGENCY_DATA = None


def get_embedder():
    global _EMBEDDER
    if _EMBEDDER is None:
        model_path = verify_model_snapshot(
            "embedding",
            configured_path=settings.embedding_model_path,
            configured_identity=settings.embedding_model,
            configured_revision=settings.embedding_model_revision,
            configured_dimension=settings.embedding_dimension,
        )
        from sentence_transformers import SentenceTransformer

        try:
            candidate = SentenceTransformer(str(model_path), local_files_only=True)
        except Exception as exc:
            raise ArtifactIntegrityError(
                "Approved local embedding snapshot could not be loaded"
            ) from exc
        try:
            dim_fn = getattr(candidate, "get_embedding_dimension", None) or candidate.get_sentence_embedding_dimension
            actual_dimension = dim_fn()
        except Exception as exc:
            raise ArtifactIntegrityError("Embedding model dimension could not be verified") from exc
        if actual_dimension != settings.embedding_dimension:
            raise ArtifactIntegrityError("Embedding model dimension is incompatible")
        _EMBEDDER = candidate
    return _EMBEDDER


def _validate_classifier_artifact(data: Any, kind: str) -> None:
    manifest = load_artifact_manifest()
    spec = manifest["classifiers"]
    if not isinstance(data, dict):
        raise ArtifactIntegrityError(f"Malformed {kind} classifier artifact")
    model = data.get("model")
    classes = data.get("classes")
    if model is None or not hasattr(model, "predict_proba") or not isinstance(classes, (list, tuple, np.ndarray)):
        raise ArtifactIntegrityError(f"Malformed {kind} classifier artifact")
    class_list = [str(value) for value in classes]
    expected_classes = spec[f"{kind}_classes"]
    if set(class_list) != set(expected_classes) or len(class_list) != len(expected_classes):
        raise ArtifactIntegrityError(f"{kind.capitalize()} classifier classes are incompatible")
    model_classes = getattr(model, "classes_", None)
    if model_classes is not None and [str(value) for value in model_classes] != class_list:
        raise ArtifactIntegrityError(f"{kind.capitalize()} classifier class order is inconsistent")
    model_dimension = getattr(model, "n_features_in_", None)
    if model_dimension is not None and int(model_dimension) != spec["embedding_dimension"]:
        raise ArtifactIntegrityError(f"{kind.capitalize()} classifier dimension is incompatible")


def _load_classifier_artifact(path: Path, kind: str):
    # Verify all three approved classifier-related files before deserializing
    # either pickle. Then re-hash the exact stream passed to pickle.load.
    verified = verify_classifier_artifacts()
    resolved_path = path.resolve(strict=True)
    expected_hash = verified.get(resolved_path)
    if expected_hash is None:
        raise ArtifactIntegrityError(f"{kind.capitalize()} classifier path is not approved")
    data = load_verified_pickle(resolved_path, expected_hash)
    _validate_classifier_artifact(data, kind)
    return data


def load_intent_model():
    global _INTENT_DATA
    if _INTENT_DATA is None:
        _INTENT_DATA = _load_classifier_artifact(INTENT_MODEL_PATH, "intent")
    return _INTENT_DATA


def load_urgency_model():
    global _URGENCY_DATA
    if _URGENCY_DATA is None:
        _URGENCY_DATA = _load_classifier_artifact(URGENCY_MODEL_PATH, "urgency")
    return _URGENCY_DATA


# ---------------------------------------------------------------------------
# Public Pillar B API — split functions
# ---------------------------------------------------------------------------

def classify_intent(query_text: str) -> dict[str, Any]:
    """
    Always runs in every ablation arm (full / no_ehr / no_classifier / unified_context).

    Returns:
        intent            : str     — one of the 5 supported intent labels
        intent_confidence : float   — max posterior probability
        intent_probs      : dict    — per-class posteriors
        route             : str     — 'draft' | 'unsupported'
        embedding         : ndarray — reusable by classify_urgency() to avoid double-encode
    """
    embedder = get_embedder()
    intent_data = load_intent_model()

    intent_clf = intent_data.get("model") if isinstance(intent_data, dict) else None
    intent_classes = intent_data.get("classes") if isinstance(intent_data, dict) else None
    if intent_clf is None or intent_classes is None or not hasattr(intent_clf, "predict_proba"):
        raise ValueError(
            "Malformed intent classifier artifact: missing 'model' or 'classes', "
            "or model lacks predict_proba method."
        )

    # Decoupled tau_intent retrieval with defensive range validation [0.0, 1.0]:
    # 1. Prefer valid tau_intent stored directly in the intent artifact
    # 2. Fall back to valid legacy tau_intent from urgency artifact when needed
    # 3. Fall back to DEFAULT_TAU_INTENT (0.45) when neither source provides a valid value
    tau_intent = None
    if isinstance(intent_data, dict):
        tau_intent = validate_tau_intent(intent_data.get("tau_intent"))

    if tau_intent is None:
        try:
            urgency_data = load_urgency_model()
            if isinstance(urgency_data, dict):
                tau_intent = validate_tau_intent(urgency_data.get("tau_intent"))
        except Exception:
            tau_intent = None

    if tau_intent is None:
        tau_intent = DEFAULT_TAU_INTENT

    emb: ndarray = embedder.encode([query_text], normalize_embeddings=True)

    intent_probs_arr = intent_clf.predict_proba(emb)[0]
    top_idx = int(np.argmax(intent_probs_arr))
    intent_conf = float(intent_probs_arr[top_idx])
    pred_intent: str = intent_classes[top_idx]

    intent_prob_dict = {
        cls: round(float(p), 4)
        for cls, p in zip(intent_classes, intent_probs_arr)
    }

    route = "unsupported" if intent_conf < tau_intent else "draft"

    # ── Dual-Intent Ambiguity Detection (Decision D-007) ──────────────────────
    # For Adverse Drug Reactions (ADRs) or symptoms after taking medications,
    # posterior mass often splits between symptom_report and medication_query.
    is_dual_intent = False
    secondary_intent = None
    p_symptom = float(intent_prob_dict.get("symptom_report", 0.0))
    p_medication = float(intent_prob_dict.get("medication_query", 0.0))

    if pred_intent in ("symptom_report", "medication_query"):
        other_intent = "medication_query" if pred_intent == "symptom_report" else "symptom_report"
        other_prob = p_medication if pred_intent == "symptom_report" else p_symptom
        if other_prob >= 0.02 or abs(p_symptom - p_medication) <= 0.35:
            is_dual_intent = True
            secondary_intent = other_intent

    return {
        "intent": pred_intent,
        "intent_confidence": round(intent_conf, 4),
        "intent_probs": intent_prob_dict,
        "route": route,
        "is_dual_intent": is_dual_intent,
        "secondary_intent": secondary_intent,
        "embedding": emb,  # pass this to classify_urgency() to skip re-encoding
    }


REQUIRED_URGENCY_CLASSES = {"routine", "soon", "urgent"}


def validate_urgency_classes(classes: Any, num_probs: int | None = None) -> dict[str, int]:
    """
    Validates that model class metadata contains exactly {'routine', 'soon', 'urgent'}
    without duplicates, and that probability vector dimensions match class count.

    Returns a mapping {class_name: index_in_classes}.
    Raises ValueError on any metadata or dimension anomaly.
    """
    if not isinstance(classes, (list, tuple, np.ndarray)):
        raise ValueError(
            f"Urgency classes metadata must be a list, tuple, or ndarray, got {type(classes).__name__}"
        )

    class_list = [str(c) for c in classes]
    if len(class_list) != len(set(class_list)):
        raise ValueError(f"Urgency classes metadata contains duplicate classes: {class_list}")

    class_set = set(class_list)
    if class_set != REQUIRED_URGENCY_CLASSES:
        missing = REQUIRED_URGENCY_CLASSES - class_set
        unexpected = class_set - REQUIRED_URGENCY_CLASSES
        err_parts = []
        if missing:
            err_parts.append(f"missing {sorted(list(missing))}")
        if unexpected:
            err_parts.append(f"unexpected {sorted(list(unexpected))}")
        raise ValueError(
            f"Invalid urgency model classes ({', '.join(err_parts)}): "
            f"expected {sorted(list(REQUIRED_URGENCY_CLASSES))}, got {class_list}"
        )

    if num_probs is not None and len(class_list) != num_probs:
        raise ValueError(
            f"Urgency probability vector length ({num_probs}) does not match class count ({len(class_list)})"
        )

    return {c: class_list.index(c) for c in REQUIRED_URGENCY_CLASSES}


def classify_urgency(
    query_text: str,
    embedding: ndarray | None = None,
) -> dict[str, Any]:
    """
    Skipped in the no_classifier ablation arm.
    Accepts a pre-computed embedding from classify_intent() to avoid double-encoding.

    Returns:
        urgency_classifier : str   — routine | soon | urgent
        urgency_score      : float — winning class posterior
        urgency_probs      : dict  — per-class posteriors
    """
    urgency_data = load_urgency_model()
    urgency_clf = urgency_data["model"]
    urgency_classes: list[str] = urgency_data["classes"]
    tau_high: float = urgency_data.get("tau_high", 0.25)

    if embedding is None:
        embedding = get_embedder().encode([query_text], normalize_embeddings=True)

    urgency_probs_arr = urgency_clf.predict_proba(embedding)[0]

    class_indices = validate_urgency_classes(urgency_classes, len(urgency_probs_arr))

    urgent_idx = class_indices["urgent"]
    soon_idx = class_indices["soon"]
    routine_idx = class_indices["routine"]

    urgent_prob = float(urgency_probs_arr[urgent_idx])
    soon_prob = float(urgency_probs_arr[soon_idx])
    routine_prob = float(urgency_probs_arr[routine_idx])

    tau_soon: float = float(urgency_data.get("tau_soon", 0.30))

    if urgent_prob >= tau_high:
        pred_urgency = "urgent"
        urgency_score = urgent_prob
    elif soon_prob >= tau_soon:
        pred_urgency = "soon"
        urgency_score = soon_prob
    else:
        pred_urgency = "routine"
        urgency_score = routine_prob

    urgency_prob_dict = {
        cls: round(float(p), 4)
        for cls, p in zip(urgency_classes, urgency_probs_arr)
    }

    return {
        "urgency_classifier": pred_urgency,
        "urgency_score": round(urgency_score, 4),
        "urgency_probs": urgency_prob_dict,
    }


# ---------------------------------------------------------------------------
# Legacy wrapper — unchanged API for train_classifiers.py / evaluate_classifiers_rq2.py
# ---------------------------------------------------------------------------

def classify_query(query_text: str) -> dict[str, Any]:
    """
    Convenience wrapper that calls classify_intent() then classify_urgency()
    sharing the computed embedding. Retained so all existing training and
    evaluation scripts remain unmodified. The orchestrator calls the split
    functions directly.
    """
    intent_result = classify_intent(query_text)
    urgency_result = classify_urgency(query_text, embedding=intent_result["embedding"])

    return {
        "intent": intent_result["intent"],
        "intent_confidence": intent_result["intent_confidence"],
        "intent_probs": intent_result["intent_probs"],
        "urgency_classifier": urgency_result["urgency_classifier"],
        "urgency_score": urgency_result["urgency_score"],
        "urgency_probs": urgency_result["urgency_probs"],
        "route": intent_result["route"],
    }
