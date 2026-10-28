"""
D:\\CarePilotAI\\backend\\eval\\config.py

Pillar C Evaluation Configuration.
Defines active ablation arms, benchmark thresholds, dataset filepaths, and dataset IDs.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------------------
# Active Ablation Arms
# ---------------------------------------------------------------------------
# Note: unified_context is explicitly deferred per C0 audit Decision D-C1
# (not yet implemented as a genuine separate single-pool retrieval path).
ACTIVE_ABLATION_ARMS: list[str] = [
    "full",
    "no_ehr",
    "no_classifier",
]

from backend.app.pipeline.classify import (
    DEFAULT_TAU_INTENT,
    load_intent_model,
    load_urgency_model,
    validate_tau_intent,
)
from backend.app.pipeline.retrieve_kb import DEFAULT_ALPHA
from backend.app.pipeline.validate import (
    CONTRADICTION_CEILING,
    COVERAGE_THRESHOLD,
    NLI_PASS_THRESHOLD,
    NLI_WARN_THRESHOLD,
)
from backend.eval.metrics.ehr_fact_accuracy import (
    LAB_DATE_WINDOW_DAYS,
    LAB_VALUE_TOLERANCE,
)

# ---------------------------------------------------------------------------
# Evaluation Thresholds & Hyperparameters
# Imported directly from pipeline modules to guarantee provenance consistency.
# ---------------------------------------------------------------------------
try:
    _urg_model = load_urgency_model()
    tau_high: float = float(_urg_model["tau_high"])
    tau_soon: float = float(_urg_model["tau_soon"])

    # Retrieve tau_intent with defensive range validation [0.0, 1.0]:
    # 1. Prefer valid tau_intent from intent model
    # 2. Fall back to valid legacy tau_intent from urgency model
    # 3. Fall back to DEFAULT_TAU_INTENT (0.45)
    tau_intent_val = None
    try:
        _intent_model = load_intent_model()
        if isinstance(_intent_model, dict):
            tau_intent_val = validate_tau_intent(_intent_model.get("tau_intent"))
    except Exception:
        tau_intent_val = None

    if tau_intent_val is None:
        if isinstance(_urg_model, dict):
            tau_intent_val = validate_tau_intent(_urg_model.get("tau_intent"))

    if tau_intent_val is None:
        tau_intent_val = DEFAULT_TAU_INTENT

    tau_intent: float = float(tau_intent_val)
except Exception as err:
    raise RuntimeError(
        f"Critical error loading pipeline model/thresholds in eval.config: {err}"
    ) from err

retrieval_alpha: float = DEFAULT_ALPHA

THRESHOLDS: dict[str, Any] = {
    "coverage_threshold": COVERAGE_THRESHOLD,            # Citation coverage floor (0.80)
    "faithfulness_threshold": COVERAGE_THRESHOLD,        # Alias for backward compatibility
    "nli_pass_threshold": NLI_PASS_THRESHOLD,            # NLI sentence entailment floor (0.15)
    "nli_warn_threshold": NLI_WARN_THRESHOLD,            # NLI sentence entailment warning floor (0.001)
    "nli_entailment_threshold": NLI_PASS_THRESHOLD,      # Alias for backward compatibility
    "contradiction_ceiling": CONTRADICTION_CEILING,      # Hallucination/contradiction ceiling (0.05)
    "urgency_tau_high": tau_high,                        # High urgency classification cutoff (0.25)
    "tau_high": tau_high,                                # Direct pipeline constant name
    "tau_soon": tau_soon,                                # Routine vs soon threshold (0.30)
    "tau_intent": tau_intent,                            # Supported intent confidence floor (0.45)
    "retrieval_alpha": retrieval_alpha,                  # Dense / BM25 convex combination weight
    "lab_tolerance_relative": LAB_VALUE_TOLERANCE,       # EHR-fact relative numeric tolerance
    "lab_date_window_days": LAB_DATE_WINDOW_DAYS,        # EHR-fact approximate date window
}


# ---------------------------------------------------------------------------
# Artifact & Model Provenance Identifiers
# ---------------------------------------------------------------------------
KB_SNAPSHOT_ID = "v5"
EHR_DATASET_ID = "carepilot_v3"
PROMPT_VERSION = "v1"
LLM_MODEL = "qwen3:8b"

# ---------------------------------------------------------------------------
# Dataset File Paths
# ---------------------------------------------------------------------------
DATA_DIR = PROJECT_ROOT / "data" / "queries"

DATASET_PATHS: dict[str, Path] = {
    "gold_candidate": DATA_DIR / "gold_scripted_candidate.jsonl",
    "gold_pilot": PROJECT_ROOT / "data" / "annotation" / "gold_synthetic_pilot.jsonl",
    "silver": DATA_DIR / "silver.jsonl",
    "rq3": DATA_DIR / "rq3_stream.jsonl",
}

# Allowed split names
SUPPORTED_SPLITS = [
    "gold-dev",
    "gold-test",
    "gold-synthetic",
    "silver-dev",
    "silver-test",
    "rq3",
]
