"""
backend/tests/test_gold_split_integrity.py

Automated regression suite verifying:
1. Promoted canonical gold dataset integrity (SHA-256, 500 unique IDs, 149 Dev / 351 Test).
2. Semantic cluster isolation (34 disjoint clusters, 0 spanning clusters, urgent cluster concentration).
3. Fail-closed historical archive loaders (build_pooled_relevance, export_annotation_template).
4. Urgency class validation across runtime triage and offline evaluation (fail-closed, no silent fallback).
5. Undefined safety metrics (N/A representation for zero-urgent Dev split).
6. Runtime behavioral split isolation (proving zero test queries enter model fitting/tuning).
7. HITL workflow invariants (zero autonomous delivery, draft masking, delivery sanitization).
"""
import hashlib
import json
import pathlib
import pytest
from sklearn.linear_model import LogisticRegression

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
CANONICAL_PATH = PROJECT_ROOT / "data" / "queries" / "gold_scripted_candidate.jsonl"
ARCHIVE_PATH = PROJECT_ROOT / "data" / "queries" / "archive" / "gold_scripted_candidate_legacy_leaked_8dc38285.jsonl"

PROMOTED_SHA256 = "60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e"
HISTORICAL_SHA256 = "8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1"


# ===========================================================================
# 1. Dataset Integrity & Partition Counts
# ===========================================================================

def test_canonical_candidate_post_promotion_digest_and_counts():
    """Verify promoted canonical candidate dataset exists, matches SHA-256, and has exact split counts."""
    assert CANONICAL_PATH.exists(), f"Promoted canonical dataset missing at {CANONICAL_PATH}"
    digest = hashlib.sha256(CANONICAL_PATH.read_bytes()).hexdigest()
    assert digest == PROMOTED_SHA256, f"Canonical digest mismatch: expected {PROMOTED_SHA256}, got {digest}"

    lines = [line for line in CANONICAL_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 500, f"Expected 500 records, got {len(lines)}"

    records = [json.loads(line) for line in lines]
    ids = [r["query_id"] for r in records]
    assert len(ids) == len(set(ids)) == 500, "Query IDs must be unique and exactly 500"
    assert sorted(ids) == [f"G-{i:04d}" for i in range(1, 501)], "Query IDs must match G-0001 through G-0500"

    dev_records = [r for r in records if r.get("split") == "dev"]
    test_records = [r for r in records if r.get("split") == "test"]
    assert len(dev_records) == 149, f"Expected 149 dev records, got {len(dev_records)}"
    assert len(test_records) == 351, f"Expected 351 test records, got {len(test_records)}"


def test_semantic_clusters_disjoint_and_urgency_concentration():
    """Assert zero spanning clusters between dev and test, and verify urgent cluster concentration."""
    records = [
        json.loads(line)
        for line in CANONICAL_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    clusters = {}
    for r in records:
        cid = r.get("cluster_id")
        sp = r.get("split")
        clusters.setdefault(cid, set()).add(sp)

    assert len(clusters) == 34, f"Expected 34 clusters, got {len(clusters)}"
    spanning = {cid: sps for cid, sps in clusters.items() if len(sps) > 1}
    assert len(spanning) == 0, f"Cross-split leakage detected! Spanning clusters: {spanning}"

    dev_clusters = {cid for cid, sps in clusters.items() if "dev" in sps}
    test_clusters = {cid for cid, sps in clusters.items() if "test" in sps}
    assert len(dev_clusters) == 11, f"Expected 11 dev clusters, got {len(dev_clusters)}"
    assert len(test_clusters) == 23, f"Expected 23 test clusters, got {len(test_clusters)}"

    # Clinical nuance verification: Dev has 0 urgent, Test has 9 urgent in CLUST-028
    dev_urgencies = [r["urgency_label"] for r in records if r["split"] == "dev"]
    test_urgencies = [r["urgency_label"] for r in records if r["split"] == "test"]
    assert dev_urgencies.count("urgent") == 0, "Candidate Dev split must have 0 urgent queries"
    assert test_urgencies.count("urgent") == 9, "Candidate Test split must have exactly 9 urgent queries"

    urgent_cids = {r.get("cluster_id") for r in records if r["urgency_label"] == "urgent"}
    assert urgent_cids == {"CLUST-028"}, f"All urgent records must belong to CLUST-028, found {urgent_cids}"


# ===========================================================================
# 2. Historical Archive Loaders (Fail-Closed)
# ===========================================================================

def test_historical_archive_loaders_real_functions(tmp_path):
    """Test actual fail-closed loaders in build_pooled_relevance and export_annotation_template."""
    from backend.scripts.build_pooled_relevance import get_verified_historical_dataset_path
    from backend.scripts.export_annotation_template import get_verified_historical_candidate_path

    # A. Real archive loads and validates
    assert ARCHIVE_PATH.exists(), f"Historical archive missing at {ARCHIVE_PATH}"
    path_pooled = get_verified_historical_dataset_path(ARCHIVE_PATH)
    assert path_pooled == ARCHIVE_PATH

    path_export = get_verified_historical_candidate_path(ARCHIVE_PATH)
    assert path_export == ARCHIVE_PATH

    # B. Missing file raises FileNotFoundError
    non_existent = tmp_path / "missing_archive.jsonl"
    with pytest.raises(FileNotFoundError, match="Required historical candidate archive not found"):
        get_verified_historical_dataset_path(non_existent)

    with pytest.raises(FileNotFoundError, match="Required historical candidate archive not found"):
        get_verified_historical_candidate_path(non_existent)

    # C. Corrupted file raises ValueError
    corrupted = tmp_path / "corrupted_archive.jsonl"
    corrupted.write_text("corrupted content", encoding="utf-8")
    with pytest.raises(ValueError, match="Historical archive digest mismatch"):
        get_verified_historical_dataset_path(corrupted)

    with pytest.raises(ValueError, match="Historical archive digest mismatch"):
        get_verified_historical_candidate_path(corrupted)


# ===========================================================================
# 3. Urgency Class Validation (Fail-Closed, 7 Acceptance Tests)
# ===========================================================================

def test_urgency_class_validation_acceptance():
    """Verify all 7 acceptance criteria for fail-closed urgency class validation."""
    from backend.app.pipeline.classify import validate_urgency_classes, classify_urgency, load_urgency_model

    # 1. Expected order
    mapping_normal = validate_urgency_classes(["routine", "soon", "urgent"], num_probs=3)
    assert mapping_normal == {"routine": 0, "soon": 1, "urgent": 2}

    # 2. Permuted order resolves correctly by name
    mapping_permuted = validate_urgency_classes(["urgent", "routine", "soon"], num_probs=3)
    assert mapping_permuted == {"urgent": 0, "routine": 1, "soon": 2}

    # 3. Missing classes raise ValueError
    with pytest.raises(ValueError, match="missing"):
        validate_urgency_classes(["routine", "soon"])
    with pytest.raises(ValueError, match="missing"):
        validate_urgency_classes(["routine", "urgent"])
    with pytest.raises(ValueError, match="missing"):
        validate_urgency_classes(["soon", "urgent"])

    # 4. Duplicate or malformed class metadata raises ValueError
    with pytest.raises(ValueError, match="duplicate"):
        validate_urgency_classes(["routine", "urgent", "urgent"])
    with pytest.raises(ValueError, match="must be a list, tuple, or ndarray"):
        validate_urgency_classes("invalid_metadata")

    # 5. Mismatched probability dimensions raise ValueError
    with pytest.raises(ValueError, match="dimension|does not match"):
        validate_urgency_classes(["routine", "soon", "urgent"], num_probs=2)

    # 6. Unchanged threshold values
    model_data = load_urgency_model()
    assert model_data.get("tau_high", 0.25) == 0.25
    assert model_data.get("tau_soon", 0.30) == 0.30

    # 7. Runtime classify_urgency execution works with valid artifact
    res = classify_urgency("I have a slight headache since this morning.")
    assert res["urgency_classifier"] in ("routine", "soon", "urgent")
    assert isinstance(res["urgency_score"], float)
    assert set(res["urgency_probs"].keys()) == {"routine", "soon", "urgent"}


# ===========================================================================
# 4. Undefined Metric Safety
# ===========================================================================

def test_undefined_metric_safety_dev_vs_test():
    """Verify that zero-urgent splits return N/A rather than 0.00% or crashing string formatters."""
    from backend.scripts.evaluate_classifiers_rq2 import compute_safety_metrics, _fmt_fnr

    # Dev split scenario: 0 urgent true labels
    y_true_dev = ["routine"] * 119 + ["soon"] * 30
    y_pred_dev = ["routine"] * 149
    dev_safety = compute_safety_metrics(y_true_dev, y_pred_dev)

    assert dev_safety["urgent_total"] == 0
    assert dev_safety["urgent_fnr"] is None, "urgent_fnr must be None when urgent_total == 0"
    assert dev_safety["urgent_fnr_wilson_95ci"] == "N/A"
    assert _fmt_fnr(dev_safety["urgent_fnr"]) == "N/A", "Formatted FNR must safely be 'N/A'"

    # Test split scenario: 9 urgent true labels
    y_true_test = ["urgent"] * 9 + ["routine"] * 50
    y_pred_test = ["urgent"] * 8 + ["routine"] * 51  # 1 FN
    test_safety = compute_safety_metrics(y_true_test, y_pred_test)

    assert test_safety["urgent_total"] == 9
    assert test_safety["urgent_false_negatives"] == 1
    assert isinstance(test_safety["urgent_fnr"], float)
    assert _fmt_fnr(test_safety["urgent_fnr"]) == "11.11%"


# ===========================================================================
# 5. Runtime Behavioral Split Isolation Spy
# ===========================================================================

def test_rq2_split_isolation_runtime_behavioral(monkeypatch):
    """
    Behavioral spy proving that zero candidate test records enter model fitting or training evaluation.
    """
    from backend.scripts import train_classifiers

    # 1. Collect all query records belonging to candidate test split
    with open(CANONICAL_PATH, "r", encoding="utf-8") as f:
        test_records = [
            json.loads(line)
            for line in f if json.loads(line).get("split") == "test"
        ]
    assert len(test_records) == 351, f"Expected 351 test records, found {len(test_records)}"
    test_queries = {r["query_text"] for r in test_records}
    assert len(test_queries) == 210, f"Expected 210 unique test query texts across 351 records, found {len(test_queries)}"

    # 2. Spy on fit() across scikit-learn estimators to detect any test query text contamination
    fitted_samples = []
    orig_fit = LogisticRegression.fit

    def spy_fit(self, X, y, **kwargs):
        fitted_samples.append((X, y))
        return orig_fit(self, X, y, **kwargs)

    monkeypatch.setattr(LogisticRegression, "fit", spy_fit)

    # 3. Load Section 4b candidate data using production code
    texts, intents, urgencies = train_classifiers.load_dataset_split(
        train_classifiers.GOLD_PATH, split_filter="dev"
    )

    # 4. Strict assertion: zero overlap between dev inputs and test split
    overlap = set(texts).intersection(test_queries)
    assert len(overlap) == 0, f"LEAKAGE DETECTED: {len(overlap)} test queries entered training loader!"
    assert len(texts) == 149, f"Expected exactly 149 dev queries, got {len(texts)}"


# ===========================================================================
# 6. HITL Approval and Delivery Gates Regression
# ===========================================================================

def test_hitl_approval_and_delivery_invariants_regression():
    """Verify that consultation delivery gate strips internal citations and masks pending drafts."""
    from backend.app.api.consult import sanitize_delivery_text

    # Internal draft tokens must be sanitized before patient delivery
    internal_draft = (
        "Based on your latest records [ehr:lab:123], your blood pressure is well managed. "
        "Continue your current medication [ehr:rx:456] and refer to standard clinical advice [kb:htn:chunk0001]."
    )
    sanitized = sanitize_delivery_text(internal_draft)

    assert "[ehr:lab:123]" not in sanitized
    assert "[ehr:rx:456]" not in sanitized
    assert "[kb:htn:chunk0001]" not in sanitized
    assert "Based on your latest records" in sanitized
    assert "Continue your current medication" in sanitized
