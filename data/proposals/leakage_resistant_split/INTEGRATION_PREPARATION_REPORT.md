# CarePilot AI — Integration Preparation Report: Verified Leakage-Resistant Split

**Repository:** `D:\CarePilotAI`  
**Git Branch:** `friend`  
**Current HEAD Commit:** `365cbc4f2f475bc8e760e683fc99f75a9c294918`  
**Date:** October 28, 2026  
**Execution Rigor:** Strict Non-Mutating Integration Preparation (Zero Project Code Edits, Zero DB Writes)  
**Target Proposal Directory:** `data/proposals/leakage_resistant_split/`  

---

## 1. Preparation Scorecard

| Task / Check | Objective | Status | Key Ground-Truth Finding |
|---|---|:---:|---|
| **Task 1** | Unified Proposal Creation | **`PASS`** | Created `gold_scripted_candidate_proposal.jsonl` (500 rows, 269,042 bytes) by combining verified dev (149) and test (351) records. |
| **Task 2** | Integrity & Field Verification | **`PASS`** | 500 unique IDs (`G-0001` to `G-0500`), 0 duplicates, disjoint partitions, 100% union match with frozen source, 0 field differences across all 14 metadata fields. Every record contains `cluster_id` and `cluster_size`. |
| **Task 3** | Digest Computation | **`PASS`** | Computed SHA-256 for unified proposal file: `60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e`. |
| **Task 4** | Config Patch Preparation & Tooling Analysis | **`PASS`** | Prepared non-applied diff for `backend/eval/config.py`. Audited all 8 scripts and tools consuming `gold_candidate`. |
| **Task 5** | Risk Analysis & Rollback Blueprint | **`PASS`** | Formulated operational risk assessment and step-by-step git/file rollback instructions. |
| **Task 6** | Immutability Safeguards | **`PASS`** | All existing project files and PostgreSQL 18 records verified 100% untouched. |

---

## 2. Inventory of Created Proposal Artifacts & Cryptographic Hashes

All files reside strictly within the dedicated isolated directory `data/proposals/leakage_resistant_split/`:

```
========================================================================================================================
Proposal Artifact File                        Rows / Size      SHA-256 Digest
========================================================================================================================
gold_scripted_candidate_proposal.jsonl        500 rows         60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e
                                              (269,042 bytes)
gold_dev_proposal.jsonl                       149 rows         184f87b74700981a34dc29992c678fef0aca3585e5efe6f8ffdb358186305b2b
                                              (80,183 bytes)
gold_test_proposal.jsonl                      351 rows         32998f6fdaa83ee0d6de872b522f712f010be8ed4ae82f322599b4fc8870ddc0
                                              (188,859 bytes)
cluster_diagnostic_report.json                34 clusters      f92d9d2ea1b61a85ed74144a4f7e71c99253ba22079a55a49618c8ddead7d905
                                              (17,734 bytes)
split_manifest_proposal.json                  1 manifest       (Includes all verified file digests)
                                              (1,586 bytes)
independent_verification_report.json          1 verification   (Machine-readable independent audit scorecard)
                                              (3,668 bytes)
INDEPENDENT_VERIFICATION_REPORT.md            1 report         (Human-readable independent audit scorecard)
                                              (7,789 bytes)
========================================================================================================================
```

---

## 3. Tooling and Loader Dependency Audit

An audit across `backend/`, `data/`, and `docs/` mapped how the evaluation harness and supporting scripts interact with `gold_scripted_candidate.jsonl`:

### Group A: Dynamic Loaders (Consume `DATASET_PATHS["gold_candidate"]`)
These components dynamically import `DATASET_PATHS` from `backend/eval/config.py`:
- [`backend/eval/query_sets.py:85`](file:///D:/CarePilotAI/backend/eval/query_sets.py#L85): Resolves `path = DATASET_PATHS["gold_candidate"]` and partitions by `row["split"] == target_subsplit`. Automatically loads the 149 Dev / 351 Test records once `DATASET_PATHS` points to the unified proposal file.
- [`backend/eval/report.py:165`](file:///D:/CarePilotAI/backend/eval/report.py#L165) & [`line 1032`](file:///D:/CarePilotAI/backend/eval/report.py#L1032): Dynamically reads `DATASET_PATHS["gold_candidate"]` for metric aggregation and citation adjudication.

### Group B: Static Scripts (Hardcode File Path)
These utility scripts directly concatenate `PROJECT_ROOT / "data" / "queries" / "gold_scripted_candidate.jsonl"`:
- [`backend/eval/diversity_report.py:179`](file:///D:/CarePilotAI/backend/eval/diversity_report.py#L179): `gold_path = DATA_DIR / "gold_scripted_candidate.jsonl"`
- [`backend/scripts/train_classifiers.py:33`](file:///D:/CarePilotAI/backend/scripts/train_classifiers.py#L33): Direct path reference.
- [`backend/scripts/evaluate_classifiers_rq2.py:36`](file:///D:/CarePilotAI/backend/scripts/evaluate_classifiers_rq2.py#L36): Direct path reference.
- [`backend/scripts/build_pooled_relevance.py:32`](file:///D:/CarePilotAI/backend/scripts/build_pooled_relevance.py#L32): Direct path reference.
- [`backend/scripts/tune_retrieval_alpha.py:27`](file:///D:/CarePilotAI/backend/scripts/tune_retrieval_alpha.py#L27): Direct path reference.

---

## 4. Proposed Configuration Patch (For Future Authorized Adoption)

Two implementation strategies are prepared for review. **Neither patch has been applied.**

### Strategy A: Config Pointer Redirection (Non-Destructive)
Redirect `DATASET_PATHS["gold_candidate"]` to the unified proposal file in `data/proposals/`. The frozen file `data/queries/gold_scripted_candidate.jsonl` remains completely untouched.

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
*Impact:* `query_sets.py` and `report.py` immediately load the leakage-free split. Static scripts in `backend/scripts/` continue reading the original file until updated.

### Strategy B: Canonical Promotion with Archive (Full Ecosystem Alignment)
Safely archive the legacy leaked candidate file, then promote the unified proposal into `data/queries/gold_scripted_candidate.jsonl`:
1. `mv data/queries/gold_scripted_candidate.jsonl data/queries/archive/gold_scripted_candidate_legacy_leaked.jsonl`
2. `cp data/proposals/leakage_resistant_split/gold_scripted_candidate_proposal.jsonl data/queries/gold_scripted_candidate.jsonl`
3. Zero code changes required in `backend/eval/config.py`, `query_sets.py`, or `backend/scripts/*.py`.

---

## 5. Manifest Implications (`docs/eval_manifest.json`)

1. **Manifest Tooling:**  
   [`backend/eval/tools/make_manifest.py`](file:///D:/CarePilotAI/backend/eval/tools/make_manifest.py) generates `docs/eval_manifest.json` by hashing active pipeline and dataset assets.
2. **Required Manifest Update:**  
   If Strategy A or B is approved, `make_manifest.py` should be updated to track the new gold candidate digest (`60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e`) under `files_sha256["data/queries/gold_scripted_candidate.jsonl"]`.
3. **Pillar A Manifest:**  
   `data/manifests/pillar_a_final_manifest.json` documents the legacy candidate file hash `8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1`. It should be preserved as historical provenance.

---

## 6. Risk Assessment & Safe Rollback Blueprint

### Risk Assessment
- **Metric Drop Risk (Expected Scientific Realignment):**  
  In the legacy split, candidate test metrics (e.g. Intent Macro-F1 0.6467, Urgency Macro-F1 0.6300) were artificially inflated by 24 scenario clusters crossing dev and test. When evaluated against the leakage-free split (where test contains completely unseen clinical scenarios), test accuracy and F1 scores are expected to decline. This is not a system defect—it is the elimination of optimistic bias.
- **Urgent Class Distribution Risk:**  
  Because all 9 urgent queries represent psychiatric emergency/self-harm and belong to one identical cluster (`CLUST-028`), DEV contains 0 urgent queries. Training or tuning urgency classifiers solely on DEV cannot optimize high-acuity decision boundaries without augmenting the dataset.

### Step-by-Step Rollback Instructions
If the integration patch is authorized and applied in the future, the exact rollback procedure is:
```bash
# To rollback Strategy A:
git checkout backend/eval/config.py

# To rollback Strategy B:
mv data/queries/archive/gold_scripted_candidate_legacy_leaked.jsonl data/queries/gold_scripted_candidate.jsonl

# Re-verify baseline hash
python -c "import hashlib; print(hashlib.sha256(open('data/queries/gold_scripted_candidate.jsonl', 'rb').read()).hexdigest())"
# Expected: 8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1
```

---

## 7. Verification of System Immutability

- **Tracked Code & Config:** `backend/app/core/settings.py`, `backend/app/pipeline/classify.py`, `backend/app/pipeline/orchestrator.py`, `backend/eval/config.py`, etc., match their post-Patch 3 state.
- **Frozen Datasets:** All 10 baseline source files match their SHA-256 hashes 100%.
- **PostgreSQL 18 Database:** Exactly **2,338 rows in `consultations`**, **29 rows in `eval_runs`**. Zero writes occurred.
- **Execution Mode:** Read-only preparation complete. Awaiting user authorization before applying configuration changes.
