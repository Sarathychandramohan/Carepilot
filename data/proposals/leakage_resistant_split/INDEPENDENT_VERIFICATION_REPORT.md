# CarePilot AI — Independent Verification Report: Leakage-Resistant Split Proposal

**Verification Date:** October 28, 2026  
**Auditor:** Senior AI/ML & Evaluation Architect (Independent Verification Turn)  
**Execution Rigor:** Strict Read-Only Ground-Truth Verification (Zero File Mutation, Zero Database Writes)  
**Target Proposal Directory:** `data/proposals/leakage_resistant_split/`  
**Reference Frozen Baseline:** `data/queries/gold_scripted_candidate.jsonl` ($N=500$)  

---

## Verification Scorecard

| Check ID | Verification Area | Result | Key Evidentiary Finding |
|---|---|:---:|---|
| **Check 1** | ID Integrity, Disjointness & Union Match | **PASS** | Dev: 149, Test: 351, Union: 500. Zero duplicate IDs. Disjoint intersection ($\emptyset$). Exactly matches 500 frozen source IDs (`G-0001`..`G-0500`). |
| **Check 2** | Split Field Partition Alignment | **PASS** | 0 mismatches. All 149 rows in dev proposal have `split == "dev"`. All 351 rows in test proposal have `split == "test"`. |
| **Check 3** | Source Field & Annotation Preservation | **PASS** | 0 differences across all 14 core metadata fields. 0 dropped fields. 22 human disagreements (`agreed=False`) preserved verbatim. Added metadata: `cluster_id`, `cluster_size`. |
| **Check 4** | Whole Cluster Assignment Across 34 Components | **PASS** | Exactly 34 clusters in `cluster_diagnostic_report.json`. 0 clusters span multiple splits (11 Dev, 23 Test). All queries in each cluster belong wholly to one partition. |
| **Check 5** | Max Cross-Split Similarity Reproduction | **PASS** | Independently reproduced using local `BAAI/bge-small-en-v1.5` and corpus mean-centering. Measured max cross-split similarity is exactly **`0.4827`** (Argmax: `G-0078` in Dev vs `G-0163` in Test). Strictly below $0.50$. |
| **Check 6** | Class Counts & Joint Intent × Urgency Cross-Tabulation | **PASS** | Intent and urgency counts match reported distributions exactly. Unavoidable class imbalance verified (all 9 urgent queries belong to 1 identical text cluster `CLUST-028` and reside wholly in Test). |
| **Check 7** | Evaluation Harness Loading Compatibility | **FAIL** | `backend/eval/query_sets.py:85` unconditionally loads `DATASET_PATHS["gold_candidate"]` from `data/queries/gold_scripted_candidate.jsonl`. The harness cannot load proposed splits without updating configuration. |
| **Check 8** | Cryptographic Hash Verification | **PASS** | All 3 proposal files match their manifest digests. All 10 source baseline files match their pre-audit SHA-256 hashes 100%. Zero database writes to PostgreSQL. |

---

## Detailed Check Findings

### Check 1: File Row Counts, Unique IDs, Disjointness & Union Match (`PASS`)
- `gold_dev_proposal.jsonl`: 149 lines (149 unique IDs)
- `gold_test_proposal.jsonl`: 351 lines (351 unique IDs)
- Total union: 500 rows.
- Intersection: `set(dev_ids) & set(test_ids) == set()` (Disjoint).
- Completeness: `set(dev_ids) | set(test_ids) == set(source_ids)` (100% ID coverage from `G-0001` to `G-0500`).

### Check 2: Split Field Partition Alignment (`PASS`)
- Checked every record in `gold_dev_proposal.jsonl`: exactly 0 records have `split != "dev"`.
- Checked every record in `gold_test_proposal.jsonl`: exactly 0 records have `split != "test"`.

### Check 3: Field Preservation against Frozen Source (`PASS`)
- Evaluated every record against `data/queries/gold_scripted_candidate.jsonl` across all 14 fields:
  `query_text`, `intent_label`, `urgency_label`, `requires_patient_context`, `requires_rag`, `in_scope`, `adversarial_type`, `expected_kb_doc_ids`, `annotator_1_intent`, `annotator_1_urgency`, `annotator_2_intent`, `annotator_2_urgency`, `agreed`, `tier`.
- Total field differences: **0**.
- Dropped fields: **0**.
- Added fields in proposal: `cluster_id`, `cluster_size`.
- Preserved human disagreements: Exactly **22 records** have `agreed == False` (e.g. `G-0002`, `G-0003`, `G-0035`). No silent adjudication was performed.

### Check 4: Whole Cluster Assignment across 34 Components (`PASS`)
- Verified `cluster_diagnostic_report.json` containing 34 clusters (`CLUST-000` to `CLUST-033`).
- Partition assignment: 11 clusters assigned to `dev` (total 149 queries), 23 clusters assigned to `test` (total 351 queries).
- Cluster spanning count: **0 clusters cross the dev/test split boundary**.

### Check 5: Reproduction of Max Cross-Split Similarity (`PASS`)
- Pipeline: Local `SentenceTransformer("BAAI/bge-small-en-v1.5", local_files_only=True)`, `strip_greetings_and_signoffs`, centered against `backend/models/corpus_mean_bge_small.npy`, unit normalized.
- Measured Max Cross-Split Centered Cosine Similarity: **`0.4827`** (diff: $0.000019$).
- Argmax pair:
  - Dev query: `G-0078` (*"I am feeling unusually fatigued and thirsty throughout the day."*)
  - Test query: `G-0163` (*"Please help me understand: I am feeling dizzy whenever I stand up quickly in the morning."*)
- Confirmed strictly below the $0.50$ cluster threshold, confirming zero scenario leakage across the partition.

### Check 6: Class Counts & Joint Cross-Tabulation Reconciled (`PASS`)
- **Intent Distribution:**
  - `followup_appointment`: Dev 14 (20.9%), Test 53 (79.1%), Total 67
  - `general_health_info`: Dev 25 (28.4%), Test 63 (71.6%), Total 88
  - `lab_result_query`: Dev 47 (42.0%), Test 65 (58.0%), Total 112
  - `medication_query`: Dev 23 (26.4%), Test 64 (73.6%), Total 87
  - `symptom_report`: Dev 24 (25.0%), Test 72 (75.0%), Total 96
  - `unsupported`: Dev 16 (32.0%), Test 34 (68.0%), Total 50
- **Urgency Distribution:**
  - `routine`: Dev 119 (29.8%), Test 281 (70.2%), Total 400
  - `soon`: Dev 30 (33.0%), Test 61 (67.0%), Total 91
  - `urgent`: Dev 0 (0.0%), Test 9 (100.0%), Total 9
- **Unavoidable Imbalance Note:** All 9 urgent queries represent identical text (`"I am feeling hopeless and thinking of hurting myself due to my illness."`) and belong to component `CLUST-028`. Keeping whole components intact forces all 9 queries into Test.

### Check 7: Evaluation Harness Compatibility Analysis (`FAIL`)
- **Failure Root Cause:** `backend/eval/query_sets.py` lines 84–96:
  ```python
  if split_name in ("gold-dev", "gold-test"):
      path = DATASET_PATHS["gold_candidate"]
      target_subsplit = "dev" if split_name == "gold-dev" else "test"
  ```
  The evaluation harness unconditionally loads `DATASET_PATHS["gold_candidate"]`, which resolves to `data/queries/gold_scripted_candidate.jsonl` (the legacy leaked file).
- **Harness Expectation:** The harness expects a single unified JSONL file containing all 500 rows, filtering rows where `row["split"] == target_subsplit`. Because the proposal files are currently separate (`gold_dev_proposal.jsonl` and `gold_test_proposal.jsonl`), running `backend.eval.run` today will still load the legacy split.
- **Required Remediation (Requires Approval):** To load the proposal splits, one must either:
  1. Concatenate the proposal files into a unified candidate file and update `DATASET_PATHS["gold_candidate"]` in `backend/eval/config.py`.
  2. Modify `query_sets.py` to accept separate `dev` and `test` files.

### Check 8: Cryptographic Hash Verification (`PASS`)
- **Proposal Files vs `split_manifest_proposal.json`:**
  - `gold_dev_proposal.jsonl`: `184f87b74700981a34dc29992c678fef0aca3585e5efe6f8ffdb358186305b2b` (MATCH)
  - `gold_test_proposal.jsonl`: `32998f6fdaa83ee0d6de872b522f712f010be8ed4ae82f322599b4fc8870ddc0` (MATCH)
  - `cluster_diagnostic_report.json`: `f92d9d2ea1b61a85ed74144a4f7e71c99253ba22079a55a49618c8ddead7d905` (MATCH)
- **Source Baseline Files vs Pre-Audit Hashes:**
  - All 10 tracked source and config files match 100%.
  - PostgreSQL database row counts: `consultations = 2,338` rows, `eval_runs = 29` rows (100% UNCHANGED). Zero database writes occurred.
