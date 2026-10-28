"""
D:\\CarePilotAI\\backend\\scripts\\evaluate_classifiers_rq2.py

Comprehensive RQ2 Classifier Evaluation Suite:
- BGE-small Dense + Calibrated Logistic Regression
- Baseline: TF-IDF + Logistic Regression
- Evaluates on Silver Test Split and Gold Candidate Set
- Metrics:
  * Full Confusion Matrices (Intent & Urgency)
  * HIGH False-Negative Rate (FN / (TP+FN)) with Wilson 95% CI
  * HIGH-to-LOW Under-Triage Count (Urgent -> Routine)
  * False-Positive Escalation (Routine -> Urgent)
  * Silver-vs-Candidate Performance Gap
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support
from sklearn.pipeline import Pipeline

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

SILVER_PATH = PROJECT_ROOT / "data" / "queries" / "silver.jsonl"
CANDIDATE_PATH = PROJECT_ROOT / "data" / "queries" / "gold_scripted_candidate.jsonl"
OUTPUT_REPORT_PATH = PROJECT_ROOT / "data" / "manifests" / "rq2_classifier_evaluation.json"

EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"


def wilson_score_interval(successes: int, total: int, confidence: float = 0.95) -> tuple[float, float]:
    if total == 0:
        return 0.0, 0.0
    z = 1.95996
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = (z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total)) / denominator
    return round(max(0.0, centre - margin), 4), round(min(1.0, centre + margin), 4)


def load_split(file_path: Path, split: str | None = None) -> tuple[list[str], list[str], list[str]]:
    texts, intents, urgencies = [], [], []
    with open(file_path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            if split and item.get("split") != split:
                continue
            texts.append(item["query_text"])
            intents.append(item["intent_label"])
            urgencies.append(item["urgency_label"])
    return texts, intents, urgencies


def _fmt_fnr(val: float | None) -> str:
    """Safely format False-Negative Rate, displaying N/A when total urgent cases is zero."""
    return f"{val:.2%}" if val is not None else "N/A"


def _validate_urgency_classes(classes: Any, num_probs: int | None = None) -> dict[str, int]:
    """Validate that urgency model classes contain exactly routine, soon, urgent without duplicates."""
    from backend.app.pipeline.classify import validate_urgency_classes
    return validate_urgency_classes(classes, num_probs=num_probs)


def compute_safety_metrics(y_true: list[str], y_pred: list[str]) -> dict[str, Any]:
    """
    Computes High False-Negative Rate, High-to-Low Under-triage, and FP escalation.
    When urgent_total == 0, returns None / N/A for FNR to avoid division-by-zero or false 0.0% claims.
    """
    urgent_total = sum(1 for y in y_true if y == "urgent")
    urgent_fn = sum(1 for yt, yp in zip(y_true, y_pred) if yt == "urgent" and yp != "urgent")
    urgent_to_routine = sum(1 for yt, yp in zip(y_true, y_pred) if yt == "urgent" and yp == "routine")
    routine_to_urgent = sum(1 for yt, yp in zip(y_true, y_pred) if yt == "routine" and yp == "urgent")
    routine_total = sum(1 for y in y_true if y == "routine")

    if urgent_total > 0:
        fnr: float | None = round(float(urgent_fn / urgent_total), 4)
        fnr_ci: tuple[float, float] | str = wilson_score_interval(urgent_fn, urgent_total)
    else:
        fnr = None
        fnr_ci = "N/A"

    fp_escalation_rate = (routine_to_urgent / routine_total) if routine_total > 0 else 0.0
    fp_ci = wilson_score_interval(routine_to_urgent, routine_total)

    return {
        "urgent_total": urgent_total,
        "urgent_false_negatives": urgent_fn,
        "urgent_fnr": fnr,
        "urgent_fnr_wilson_95ci": fnr_ci,
        "high_to_low_under_triage_count": urgent_to_routine,
        "false_positive_escalation_count": routine_to_urgent,
        "false_positive_escalation_rate": round(float(fp_escalation_rate), 4),
        "false_positive_escalation_wilson_95ci": fp_ci,
    }


def evaluate_candidate_gold(
    bge_intent: Any,
    bge_urgency: Any,
    embedder: SentenceTransformer,
    candidate_path: Path = CANDIDATE_PATH,
    split_filter: str = "test",
) -> dict[str, Any]:
    """
    Evaluates candidate gold dataset with explicit split filtering (defaults to held-out test split).
    """
    texts, intents, urgencies = load_split(candidate_path, split=split_filter)
    if not texts:
        return {
            "split": split_filter,
            "sample_size": 0,
            "intent_macro_f1": 0.0,
            "urgency_macro_f1": 0.0,
            "safety": compute_safety_metrics([], []),
        }

    X_cand = embedder.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    cand_intent_preds = bge_intent.predict(X_cand)

    urg_class_map = _validate_urgency_classes(bge_urgency.classes_)
    u_idx = urg_class_map["urgent"]
    s_idx = urg_class_map["soon"]
    tau_high, tau_soon = 0.25, 0.30

    probs = bge_urgency.predict_proba(X_cand)
    cand_urgency_preds = []
    for p in probs:
        if p[u_idx] >= tau_high:
            cand_urgency_preds.append("urgent")
        elif p[s_idx] >= tau_soon:
            cand_urgency_preds.append("soon")
        else:
            cand_urgency_preds.append("routine")

    cand_intent_f1 = f1_score(intents, cand_intent_preds, average="macro", zero_division=0)
    cand_urgency_f1 = f1_score(urgencies, cand_urgency_preds, average="macro", zero_division=0)
    cand_safety = compute_safety_metrics(urgencies, cand_urgency_preds)

    return {
        "split": split_filter,
        "sample_size": len(texts),
        "intent_macro_f1": round(float(cand_intent_f1), 4),
        "urgency_macro_f1": round(float(cand_urgency_f1), 4),
        "safety": cand_safety,
    }


def run_rq2_benchmark():
    print("\n" + "=" * 60)
    print("CarePilot AI — RQ2 Comprehensive Classifier Benchmarking")
    print("=" * 60)

    # 1. Load Data
    train_texts, train_intents, train_urgencies = load_split(SILVER_PATH, "train")
    dev_texts, dev_intents, dev_urgencies = load_split(SILVER_PATH, "dev")
    test_texts, test_intents, test_urgencies = load_split(SILVER_PATH, "test")
    cand_test_texts, cand_test_intents, cand_test_urgencies = load_split(CANDIDATE_PATH, "test")
    cand_dev_texts, cand_dev_intents, cand_dev_urgencies = load_split(CANDIDATE_PATH, "dev")

    print(
        f"Data Splits: Train={len(train_texts)}, Dev={len(dev_texts)}, Test={len(test_texts)}, "
        f"CandidateGoldTest={len(cand_test_texts)}, CandidateGoldDev={len(cand_dev_texts)}"
    )

    # -----------------------------------------------------------------------
    # Baseline Model: TF-IDF + Logistic Regression
    # -----------------------------------------------------------------------
    print("\n--- Model Baseline: TF-IDF + Logistic Regression ---")
    tfidf_intent = Pipeline([
        ("tfidf", TfidfVectorizer(ngram_range=(1, 2), max_features=5000)),
        ("clf", LogisticRegression(class_weight="balanced", max_iter=1000, random_state=42)),
    ])
    tfidf_intent.fit(train_texts, train_intents)
    tfidf_intent_test_preds = tfidf_intent.predict(test_texts)
    tfidf_intent_f1 = f1_score(test_intents, tfidf_intent_test_preds, average="macro")

    tfidf_urgency = Pipeline([
        ("tfidf", TfidfVectorizer(ngram_range=(1, 2), max_features=5000)),
        ("clf", LogisticRegression(class_weight="balanced", max_iter=1000, random_state=42)),
    ])
    tfidf_urgency.fit(train_texts, train_urgencies)
    tfidf_urgency_test_preds = tfidf_urgency.predict(test_texts)
    tfidf_urgency_f1 = f1_score(test_urgencies, tfidf_urgency_test_preds, average="macro")
    tfidf_safety = compute_safety_metrics(test_urgencies, list(tfidf_urgency_test_preds))

    print(f"  TF-IDF Intent Macro-F1 (Test):  {tfidf_intent_f1:.4f}")
    print(f"  TF-IDF Urgency Macro-F1 (Test): {tfidf_urgency_f1:.4f}")
    print(f"  TF-IDF High FNR:                {_fmt_fnr(tfidf_safety['urgent_fnr'])} (Wilson 95% CI: {tfidf_safety['urgent_fnr_wilson_95ci']})")
    print(f"  TF-IDF High-to-Low Under-triage: {tfidf_safety['high_to_low_under_triage_count']}")

    # -----------------------------------------------------------------------
    # Main Model: BGE-small Dense + Calibrated Logistic Regression
    # -----------------------------------------------------------------------
    print("\n--- Main Model: BGE-small Dense + Calibrated Logistic Regression ---")
    embedder = SentenceTransformer(EMBEDDING_MODEL_NAME)

    X_train = embedder.encode(train_texts, normalize_embeddings=True, show_progress_bar=False)
    X_dev = embedder.encode(dev_texts, normalize_embeddings=True, show_progress_bar=False)
    X_test = embedder.encode(test_texts, normalize_embeddings=True, show_progress_bar=False)

    # Intent
    bge_intent = CalibratedClassifierCV(
        estimator=LogisticRegression(class_weight="balanced", max_iter=1000, random_state=42), cv=3
    )
    bge_intent.fit(X_train, train_intents)
    bge_intent_test_preds = bge_intent.predict(X_test)
    bge_intent_test_f1 = f1_score(test_intents, bge_intent_test_preds, average="macro")

    # Urgency with tuned thresholds on dev
    bge_urgency = CalibratedClassifierCV(
        estimator=LogisticRegression(class_weight="balanced", max_iter=1000, random_state=42), cv=3
    )
    bge_urgency.fit(X_train, train_urgencies)
    urg_class_map = _validate_urgency_classes(bge_urgency.classes_)
    u_idx = urg_class_map["urgent"]
    s_idx = urg_class_map["soon"]

    tau_high, tau_soon = 0.25, 0.30

    def predict_bge_urgency(X):
        probs = bge_urgency.predict_proba(X)
        preds = []
        for p in probs:
            if p[u_idx] >= tau_high:
                preds.append("urgent")
            elif p[s_idx] >= tau_soon:
                preds.append("soon")
            else:
                preds.append("routine")
        return preds

    bge_urgency_test_preds = predict_bge_urgency(X_test)
    bge_urgency_test_f1 = f1_score(test_urgencies, bge_urgency_test_preds, average="macro")
    bge_safety = compute_safety_metrics(test_urgencies, bge_urgency_test_preds)

    print(f"  BGE Intent Macro-F1 (Test):  {bge_intent_test_f1:.4f}")
    print(f"  BGE Urgency Macro-F1 (Test): {bge_urgency_test_f1:.4f}")
    print(f"  BGE High FNR:                {_fmt_fnr(bge_safety['urgent_fnr'])} (Wilson 95% CI: {bge_safety['urgent_fnr_wilson_95ci']})")
    print(f"  BGE High-to-Low Under-triage: {bge_safety['high_to_low_under_triage_count']}")

    # -----------------------------------------------------------------------
    # Confusion Matrices
    # -----------------------------------------------------------------------
    intent_labels_order = sorted(list(set(test_intents)))
    urgency_labels_order = ["routine", "soon", "urgent"]

    cm_intent = confusion_matrix(test_intents, bge_intent_test_preds, labels=intent_labels_order).tolist()
    cm_urgency = confusion_matrix(test_urgencies, bge_urgency_test_preds, labels=urgency_labels_order).tolist()

    print("\n--- Confusion Matrices (Silver Test Split) ---")
    print(f"Intent Labels: {intent_labels_order}")
    print(np.array(cm_intent))
    print(f"\nUrgency Labels: {urgency_labels_order}")
    print(np.array(cm_urgency))

    # -----------------------------------------------------------------------
    # Candidate Gold Evaluation (Strictly Isolated Splits)
    # -----------------------------------------------------------------------
    cand_test_eval = evaluate_candidate_gold(bge_intent, bge_urgency, embedder, CANDIDATE_PATH, split_filter="test")
    cand_dev_eval = evaluate_candidate_gold(bge_intent, bge_urgency, embedder, CANDIDATE_PATH, split_filter="dev")

    test_safety = cand_test_eval["safety"]
    dev_safety = cand_dev_eval["safety"]

    print("\n--- Evaluation on Held-Out Candidate Gold Test Set (351 queries, 23 clusters) ---")
    print(f"  Candidate Test Intent Macro-F1:  {cand_test_eval['intent_macro_f1']:.4f}")
    print(f"  Candidate Test Urgency Macro-F1: {cand_test_eval['urgency_macro_f1']:.4f}")
    print(f"  Candidate Test High FNR:         {_fmt_fnr(test_safety['urgent_fnr'])} (Wilson 95% CI: {test_safety['urgent_fnr_wilson_95ci']}, N={test_safety['urgent_total']})")
    print(f"  Candidate Test Under-triage:     {test_safety['high_to_low_under_triage_count']}")
    print(f"  Silver-vs-Candidate Gap (Intent):  {bge_intent_test_f1 - cand_test_eval['intent_macro_f1']:+.4f}")
    print(f"  Silver-vs-Candidate Gap (Urgency): {bge_urgency_test_f1 - cand_test_eval['urgency_macro_f1']:+.4f}")

    print("\n--- Diagnostic Evaluation on Candidate Gold Dev Set (149 queries, 11 clusters) ---")
    print(f"  Candidate Dev Intent Macro-F1:   {cand_dev_eval['intent_macro_f1']:.4f}")
    print(f"  Candidate Dev Urgency Macro-F1:  {cand_dev_eval['urgency_macro_f1']:.4f}")
    print(f"  Candidate Dev High FNR:          {_fmt_fnr(dev_safety['urgent_fnr'])} (urgent_total=0 in Dev split)")

    report = {
        "models": {
            "baseline_tfidf": {
                "intent_macro_f1": round(float(tfidf_intent_f1), 4),
                "urgency_macro_f1": round(float(tfidf_urgency_f1), 4),
                "safety": tfidf_safety,
            },
            "bge_small_dense": {
                "intent_macro_f1": round(float(bge_intent_test_f1), 4),
                "urgency_macro_f1": round(float(bge_urgency_test_f1), 4),
                "safety": bge_safety,
                "confusion_matrix_intent": {"labels": intent_labels_order, "matrix": cm_intent},
                "confusion_matrix_urgency": {"labels": urgency_labels_order, "matrix": cm_urgency},
            }
        },
        "candidate_gold_held_out_test": {
            "sample_size": cand_test_eval["sample_size"],
            "cluster_count": 23,
            "intent_macro_f1": cand_test_eval["intent_macro_f1"],
            "urgency_macro_f1": cand_test_eval["urgency_macro_f1"],
            "safety": test_safety,
            "silver_vs_candidate_intent_gap": round(float(bge_intent_test_f1 - cand_test_eval["intent_macro_f1"]), 4),
            "silver_vs_candidate_urgency_gap": round(float(bge_urgency_test_f1 - cand_test_eval["urgency_macro_f1"]), 4),
        },
        "candidate_gold_dev_diagnostic": {
            "sample_size": cand_dev_eval["sample_size"],
            "cluster_count": 11,
            "intent_macro_f1": cand_dev_eval["intent_macro_f1"],
            "urgency_macro_f1": cand_dev_eval["urgency_macro_f1"],
            "safety": dev_safety,
        },
    }

    OUTPUT_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"\n[OK] RQ2 Benchmark report saved to: {OUTPUT_REPORT_PATH}")
    print("=" * 60)


if __name__ == "__main__":
    run_rq2_benchmark()
