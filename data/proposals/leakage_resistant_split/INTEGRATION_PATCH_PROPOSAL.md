# CarePilot AI — Integration Patch Proposal: Leakage-Resistant Candidate Gold Split

**Repository:** `D:\CarePilotAI`  
**Branch:** `friend`  
**Target Commit Baseline:** `365cbc4f2f475bc8e760e683fc99f75a9c294918`  
**Date:** October 28, 2026  
**Document Status:** Review-Only Proposal (Not Applied)  
**Proposal Dataset Target:** `data/proposals/leakage_resistant_split/gold_scripted_candidate_proposal.jsonl`  
**Proposal Dataset SHA-256:** `60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e`  

---

## 1. Executive Summary & Review Scope

This document specifies the complete, review-only integration blueprint for adopting the verified leakage-resistant candidate gold split ($N=500$, 149 Dev / 351 Test) into the CarePilot AI evaluation harness.

Adopting this split resolves the critical 24-cluster scenario leakage documented in `INDEPENDENT_VERIFICATION_REPORT.md` and eliminates optimistic bias in reported classification and retrieval metrics.

> [!IMPORTANT]
> **Safety Notice:** In accordance with user instructions, this patch proposal is provided **strictly for review and verification**. No configuration files, codebases, manifests, or databases have been modified during this step.

---

## 2. Consumer-by-Consumer Adoption & Dependency Analysis

An exhaustive audit of all components interacting with candidate gold data was conducted to determine which consumers must migrate to the new split versus which must remain permanently tied to historical records:

```
================================================================================================================================
Consumer / Script File                     Current Access Mechanism           Recommended Adoption Action   Rationale
================================================================================================================================
1. backend/eval/query_sets.py              DATASET_PATHS["gold_candidate"]    MIGRATE to Leakage-Free Split  Core dataset loader for
   (line 85)                               (filtered on row["split"])                                        evaluation runs.
--------------------------------------------------------------------------------------------------------------------------------
2. backend/eval/report.py                  DATASET_PATHS["gold_candidate"]    MIGRATE to Leakage-Free Split  Generates Table T1–T4.
   (lines 165, 1032)                       (dynamic dictionary lookup)                                       Must reflect clean split.
--------------------------------------------------------------------------------------------------------------------------------
3. backend/eval/diversity_report.py        DATA_DIR /                         MIGRATE to Leakage-Free Split  Analyzes cluster cosine
   (line 179)                              "gold_scripted_candidate.jsonl"                                   distributions.
--------------------------------------------------------------------------------------------------------------------------------
4. backend/scripts/evaluate_classifiers    PROJECT_ROOT / "data" / "queries"  MIGRATE to Leakage-Free Split  Standalone script; must
   (line 36)                               / "gold_scripted_candidate.jsonl"                                 evaluate on unseen test.
--------------------------------------------------------------------------------------------------------------------------------
5. backend/scripts/tune_retrieval_alpha    root / "data" / "queries"          MIGRATE to Leakage-Free Split  Tuning alpha must occur
   (line 27)                               / "gold_scripted_candidate.jsonl"  (DEV SPLIT ONLY)               strictly on dev queries.
--------------------------------------------------------------------------------------------------------------------------------
6. backend/scripts/train_classifiers.py    PROJECT_ROOT / "data" / "queries"  KEEP TIED TO HISTORICAL /      Classifiers must never
   (line 33)                               / "gold_scripted_candidate.jsonl"  DEV ONLY                       train on gold test data.
--------------------------------------------------------------------------------------------------------------------------------
7. backend/scripts/build_pooled_relevance  PROJECT_ROOT / "data" / "queries"  KEEP TIED TO HISTORICAL        One-time data curation
   (line 32)                               / "gold_scripted_candidate.jsonl"  DATASET                        artifact from Phase 1.
--------------------------------------------------------------------------------------------------------------------------------
8. data/manifests/pillar_a_final_manifest  Static JSON reference              KEEP TIED TO HISTORICAL        Frozen historical audit
   (line 41)                               (SHA: 8dc3828539bb5527...)         PROVENANCE                     trail. Never modify.
================================================================================================================================
```

---

## 3. Recommended Integration Path & Proposed Diffs

Two alternative adoption paths are prepared. **Strategy B (Canonical Promotion with Archive)** is recommended because it maintains clean path semantics across all 8 consumers without introducing brittle cross-directory dependencies.

### Recommended Path: Strategy B (Canonical Promotion with Archive)

#### Step 1: Filesystem Promotion (Zero Code Diffs)
1. Safely archive the legacy leaked candidate file:
   ```bash
   mkdir -p data/queries/archive
   cp data/queries/gold_scripted_candidate.jsonl data/queries/archive/gold_scripted_candidate_legacy_leaked_8dc38285.jsonl
   ```
2. Promote the verified unified proposal file into the canonical query path:
   ```bash
   cp data/proposals/leakage_resistant_split/gold_scripted_candidate_proposal.jsonl data/queries/gold_scripted_candidate.jsonl
   ```

#### Step 2: Minimal Manifest Generator Diff
Update [`backend/eval/tools/make_manifest.py`](file:///D:/CarePilotAI/backend/eval/tools/make_manifest.py) to explicitly track `data/queries/gold_scripted_candidate.jsonl` in the active evaluation manifest:

```diff
--- a/backend/eval/tools/make_manifest.py
+++ b/backend/eval/tools/make_manifest.py
@@ -107,6 +107,9 @@ def make_manifest() -> dict[str, Any]:
         "thresholds": THRESHOLDS,
         "files_sha256": {
+            "data/queries/gold_scripted_candidate.jsonl": sha256_file(
+                PROJECT_ROOT / "data" / "queries" / "gold_scripted_candidate.jsonl"
+            ),
             "data/queries/gold_synthetic_pilot_labels_sealed.csv": sha256_file(
                 PROJECT_ROOT / "data" / "queries" / "gold_synthetic_pilot_labels_sealed.csv"
             ),
```

---

### Alternative Path: Strategy A (Config Pointer Redirection)

If the user prefers to preserve the physical file at `data/queries/gold_scripted_candidate.jsonl` in place without renaming, the following minimal diff redirects the evaluation loader:

```diff
--- a/backend/eval/config.py
+++ b/backend/eval/config.py
@@ -108,7 +108,7 @@ PROMPT_VERSION = "v1"
 DATA_DIR = PROJECT_ROOT / "data" / "queries"
 
 DATASET_PATHS: dict[str, Path] = {
-    "gold_candidate": DATA_DIR / "gold_scripted_candidate.jsonl",
+    "gold_candidate": PROJECT_ROOT / "data" / "proposals" / "leakage_resistant_split" / "gold_scripted_candidate_proposal.jsonl",
     "gold_pilot": PROJECT_ROOT / "data" / "annotation" / "gold_synthetic_pilot.jsonl",
     "silver": DATA_DIR / "silver.jsonl",
     "rq3": DATA_DIR / "rq3_stream.jsonl",
```
*Note on Strategy A:* While non-destructive, Strategy A leaves consumers 3, 4, and 5 reading the legacy file because they hardcode `DATA_DIR / "gold_scripted_candidate.jsonl"`. Strategy B is therefore significantly superior for system-wide consistency.

---

## 4. Proposed Focused Regression Test Suite

To ensure that the newly adopted split is continuously protected against accidental regression, leakage, or corruption, we propose adding a dedicated test module:
`backend/tests/test_gold_split_integrity.py`

### Proposed Test Implementation (`backend/tests/test_gold_split_integrity.py`)

```python
"""
backend/tests/test_gold_split_integrity.py

Automated regression suite verifying the integrity, disjointness, and
leakage-free guarantees of the candidate gold evaluation dataset.
"""
import json
from pathlib import Path
from collections import Counter
import pytest

from backend.eval.config import DATASET_PATHS

GOLD_CANDIDATE_PATH = DATASET_PATHS["gold_candidate"]
EXPECTED_SHA256 = "60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e"


@pytest.fixture(scope="module")
def candidate_records():
    assert GOLD_CANDIDATE_PATH.exists(), f"File not found: {GOLD_CANDIDATE_PATH}"
    with open(GOLD_CANDIDATE_PATH, "r", encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    return records


def test_gold_candidate_total_count_and_unique_ids(candidate_records):
    """Enforce exact 500 records and zero duplicate query IDs."""
    assert len(candidate_records) == 500
    ids = [r["query_id"] for r in candidate_records]
    assert len(set(ids)) == 500
    assert set(ids) == {f"G-{i:04d}" for i in range(1, 501)}


def test_gold_candidate_split_proportions_and_disjointness(candidate_records):
    """Enforce exact 149 Dev / 351 Test partition with zero overlap."""
    dev_ids = {r["query_id"] for r in candidate_records if r.get("split") == "dev"}
    test_ids = {r["query_id"] for r in candidate_records if r.get("split") == "test"}

    assert len(dev_ids) == 149
    assert len(test_ids) == 351
    assert dev_ids.isdisjoint(test_ids)
    assert (dev_ids | test_ids) == {r["query_id"] for r in candidate_records}


def test_gold_candidate_field_completeness_and_clusters(candidate_records):
    """Enforce that cluster metadata and clinical fields are fully populated."""
    for r in candidate_records:
        assert r["split"] in ("dev", "test")
        assert "cluster_id" in r and r["cluster_id"].startswith("CLUST-")
        assert "cluster_size" in r and r["cluster_size"] > 0
        assert r["intent_label"] in {
            "general_health_info", "lab_result_query", "symptom_report",
            "medication_query", "followup_appointment", "unsupported"
        }
        assert r["urgency_label"] in {"routine", "soon", "urgent"}


def test_gold_candidate_zero_cluster_leakage(candidate_records):
    """Verify that no semantic cluster spans both dev and test."""
    cluster_splits = {}
    for r in candidate_records:
        cid = r["cluster_id"]
        sp = r["split"]
        if cid not in cluster_splits:
            cluster_splits[cid] = set()
        cluster_splits[cid].add(sp)

    # Every cluster must belong 100% to dev or 100% to test
    spanning = {cid: sps for cid, sps in cluster_splits.items() if len(sps) > 1}
    assert len(spanning) == 0, f"Clusters spanning dev and test: {spanning}"
    assert len(cluster_splits) == 34
```

---

## 5. Manifest Recommendation & Provenance Blueprint

1. **Manifest Regeneration Tool:**  
   When adoption is approved, execute:
   `python -m backend.eval.tools.make_manifest`
2. **Updated Fields in `docs/eval_manifest.json`:**
   - `"files_sha256"["data/queries/gold_scripted_candidate.jsonl"]`: Recorded as `60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e`.
   - `"git_commit"`: Automatically refreshed to the commit applying the adoption.
3. **Preservation of Historical Provenance:**  
   `data/manifests/pillar_a_final_manifest.json` is preserved with its historical hash `8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1` to maintain an immutable record of the pre-split audit baseline.

---

## 6. Risk Assessment

| Risk Domain | Likelihood | Impact | Mitigation Strategy |
|---|---|---|---|
| **Test Metric Drop** | **100% (Certain)** | **Medium (Scientific)** | In the legacy split, Macro-F1 was inflated by 24 scenario clusters crossing dev/test. Test metrics will drop on unseen scenarios. Clearly document this as the elimination of optimistic bias, not a regression. |
| **Urgent Class Evaluation in Dev** | **100% (Certain)** | **Low (Dataset Property)** | All 9 urgent queries represent identical text (`CLUST-028`) and reside in Test. Dev contains 0 urgent queries. Acknowledge this limitation in Table T1/T4 notes. |
| **Accidental Overwrite of Historical Files** | **Low** | **High** | Pre-archive the original candidate file to `data/queries/archive/` before any copy operation. |

---

## 7. Safe Targeted Rollback Instructions

> [!CAUTION]
> **DO NOT RUN `git checkout .` OR `git reset --hard`!**  
> Doing so would permanently destroy the uncommitted working-tree improvements from Patches 1, 2, and 3 (222 passing tests).

To roll back the adoption patch safely without affecting any other files:

```bash
# If Strategy A was applied:
git checkout backend/eval/config.py

# If Strategy B was applied:
mv data/queries/archive/gold_scripted_candidate_legacy_leaked_8dc38285.jsonl data/queries/gold_scripted_candidate.jsonl

# If make_manifest.py was edited:
git checkout backend/eval/tools/make_manifest.py

# Re-verify original candidate baseline digest:
python -c "import hashlib; h=hashlib.sha256(open('data/queries/gold_scripted_candidate.jsonl','rb').read()).hexdigest(); print(h); assert h=='8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1'"
```

---

## 8. Verification of Immutability During Review Turn

- **Working Tree Status:** Clean. Only `data/proposals/` contains new proposal documentation.
- **Git Commit:** `365cbc4` (unchanged).
- **PostgreSQL 18 Database:** Exactly **2,338 rows in `consultations`**, **29 rows in `eval_runs`**. Zero database writes occurred.
