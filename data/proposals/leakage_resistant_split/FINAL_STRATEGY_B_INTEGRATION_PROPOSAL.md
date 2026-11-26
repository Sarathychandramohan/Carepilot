# CarePilot AI — Final Strategy B Integration Proposal (Revision 5)

**Repository:** `D:\CarePilotAI`  
**Branch:** `friend`  
**Baseline Commit:** `365cbc4f2f475bc8e760e683fc99f75a9c294918`  
**Mode:** STRICT READ-ONLY. Zero application code, test, dataset, manifest, model, index, or database changes made.  
**Date:** 2026-10-28  
**Status:** Pre-Integration Proposal — Awaiting Explicit User Authorization Before Any Execution

---

## Statement of No Changes

No application code, tests, datasets, manifests, model artifacts, vector indexes, or database records were modified during this revision. All statements below are read-only observations.

**Empirically verified baseline (as of 2026-10-28T23:45 IST):**

| Asset | Expected Digest | Measured | Result |
|---|---|---|---|
| `data/queries/gold_scripted_candidate.jsonl` | `8dc38285...` | `8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1` | PASS |
| `data/proposals/.../gold_scripted_candidate_proposal.jsonl` | `60a9a6ee...` | `60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e` | PASS |
| `docs/eval_manifest.json` | `28e50086...` | `28e5008635337372a352c841512e0757d465aa8ecd520680341d977b90f83d3a` | PASS |
| `backend/tests/test_classifier_intent_threshold.py` | `33abac07...` | `33abac07f5e7738cea94a7233a463bce08a0b8632ca212cf7d06fbc8429ca8e5` | PASS |
| `git diff` (16,380 bytes) | `624b337d...` | `624b337d10deeb4c0e5adbfb4486655c42d08d97a4e0284169284371124d58fb` | PASS |
| `git diff --cached` | empty | 0 bytes | PASS |
| PostgreSQL `carepilot_v3` | 2,338 consultations / 29 eval_runs | confirmed | PASS |
| Test suite | 222 passing | 222 / 222 | PASS |

---

## 1. Working-Tree Baseline (git status --short, exact)

```
 M backend/app/core/settings.py
 M backend/app/pipeline/classify.py
 M backend/app/pipeline/orchestrator.py
 M backend/eval/config.py
 M backend/scripts/train_classifiers.py
 M backend/tests/test_eval_provenance.py
 M backend/tests/test_pillar_b_core.py
 M backend/tests/test_skip_reasons.py
?? CarePilot_AI_Backend_Audit_and_Scientific_Evaluation_Report.pdf
?? CarePilot_AI_Post_Patch_Read_Only_Audit_Report.pdf
?? backend/tests/test_classifier_intent_threshold.py
?? data/proposals/
?? docs/CarePilot_AI_Backend_Audit_and_Scientific_Evaluation_Report.pdf
?? docs/CarePilot_AI_Post_Patch_Read_Only_Audit_Report.pdf
```

**Reconciliation:** 8 tracked modified files embody Patches 1–3. `backend/tests/test_classifier_intent_threshold.py` (349 lines, SHA-256: `33abac07...`) is untracked new file from Patch 3 — it exists and is part of the baseline. Total 9 code/test files form the baseline. `git diff --cached` is empty (nothing staged).

---

## 2. Revision 5 Corrections

### 2.1 Snapshot Safety — Store Outside the Repository

**Finding:** `backups/` is listed in `.gitignore` and already exists as a Git-untracked directory within the repository. Storing a snapshot there could conflict with existing files and would not be protected from accidental `git clean`.

**Fix:** Store the pre-integration snapshot at `$env:USERPROFILE\CarePilotAI-snapshots\pre_integration_<timestamp>\` — a directory entirely outside the repository tree. This path is:
- Not subject to `git clean`
- Not subject to Strategy B promotion or patching
- New and distinct on every invocation (timestamp prevents collisions)
- Never overwritten with `-Force` on initial creation; the script aborts if the directory already exists

**Snapshot must capture:**
1. `git status --short` text
2. `git diff` bytes → save as `git_diff_baseline.patch`; verify SHA-256 = `624b337d10deeb4c0e5adbfb4486655c42d08d97a4e0284169284371124d58fb`
3. `git diff --cached` bytes → save as `git_diff_cached_baseline.txt`; verify it is empty (0 bytes)
4. `git ls-files --others --exclude-standard` text → save as `untracked_files_baseline.txt`
5. Copy of `data/queries/gold_scripted_candidate.jsonl` → verify SHA-256 = `8dc38285...` before copy, verify again after copy
6. Copy of `docs/eval_manifest.json` → verify SHA-256 = `28e50086...` before copy, verify again after copy
7. Copy of `backend/tests/test_classifier_intent_threshold.py` (untracked baseline Patch 3 test) → verify SHA-256 = `33abac07...`
8. Note: historical archive (`data/queries/archive/gold_scripted_candidate_legacy_leaked_8dc38285.jsonl`) does not exist yet pre-promotion; its absence is recorded, not snapshotted

Each artifact is verified immediately after writing. The snapshot step aborts with a fatal error if any mismatch is detected. `-Force` is never used for initial snapshot creation.

---

### 2.2 Real RQ2 Runtime Isolation

**Finding:** `evaluate_candidate_gold()` does not exist in the current codebase (`backend/scripts/evaluate_classifiers_rq2.py`). Tests that import it from the current module would fail with `ImportError` before Strategy B is applied. The proposed diff adds this function.

**Consequence for test ordering:** `TestRQ2LeakagePreventionAndBehavior` tests that call `evaluate_candidate_gold` can only run post-promotion (after the Strategy B code diff is applied). Pre-promotion, any test importing `evaluate_candidate_gold` from `evaluate_classifiers_rq2` will fail with `ImportError`.

**Clarification of evidence types:**

| Evidence Type | What it proves | Limitations |
|---|---|---|
| **AST structural** | Syntactic call arguments at parse time; `.fit()` takes `train_*` variables by name | Cannot verify runtime values, closures, dynamic assignment, or that variable identity matches data provenance |
| **Behavior-level (mock/spy)** | At runtime, a monitored function was called with specific arguments; candidate test texts did not flow through the training path | Depends on correct mock setup; does not cover real embedding model or real calibration |
| **Production path test** | Proposed: test `run_rq2_benchmark()` indirectly by checking its outputs contain `candidate_gold_heldout_test_evaluation` key and sample sizes match expected splits | Requires post-promotion file to exist |

**What the proposed tests collectively prove:**
- `load_split(path, "test")` returns exactly 351 records, `load_split(path, "dev")` returns exactly 149 records, texts are disjoint (behavior-level, runs on real file)
- `evaluate_candidate_gold()` with mock classifiers produces two disjoint dicts with correct `split` labels and sample sizes (behavior-level, runs post-promotion)
- No `.fit()` call in the post-promotion AST of `evaluate_classifiers_rq2.py` uses a variable that starts with `cand` (AST structural, post-promotion)
- `tau_high, tau_soon = 0.25, 0.30` is a hardcoded assignment in the AST — not computed from candidate data (AST structural, confirmed on current file)

**What remains unverified:**
- Whether the real embedding model produces the same result with identical inputs (not tested without running the full benchmark)
- Whether `train_classifiers.py` Section 4b (which uses `GOLD_PATH`, currently resolving to `gold_scripted_candidate.jsonl`) leaks test labels during **training runs** — this is explicitly flagged as an unverified risk in Section 6

---

### 2.3 Urgency-Class Validation — Reject, Do Not Substitute

**Finding (confirmed by inspection):** In both the current `evaluate_classifiers_rq2.py` (lines 159–160) and the proposed `evaluate_candidate_gold()`, urgency class index lookup uses fallback indices:

```python
u_idx = urg_classes.index("urgent") if "urgent" in urg_classes else 0
s_idx = urg_classes.index("soon") if "soon" in urg_classes else 1
```

**Demonstrated failure mode:** If the trained classifier outputs only `["routine", "soon"]` (missing `"urgent"`), `u_idx = 0` points to `"routine"`. Every threshold comparison `p[0] >= tau_high` now tests the *routine* probability, silently suppressing all urgent predictions. This is a **safety-critical silent failure**.

**Fix:** Replace fallback with a hard `ValueError`:

```python
def _validate_urgency_classes(classes: list[str]) -> tuple[int, int]:
    required = {"urgent", "soon", "routine"}
    missing = required - set(classes)
    if missing:
        raise ValueError(
            f"Urgency classifier is missing required classes: {missing}. "
            f"Got classes: {classes}. Cannot safely compute safety metrics."
        )
    return classes.index("urgent"), classes.index("soon")
```

**Consumer audit of `compute_safety_metrics()`:** Three call sites in the **current** `evaluate_classifiers_rq2.py` use `:.2%` format on `urgent_fnr` (lines 131, 182, 212). If `urgent_fnr` becomes `None` (proposed change), these format strings raise `TypeError`. The proposed diff must update all three print sites to use a safe formatter:

```python
def _fmt_fnr(v) -> str:
    return f"{v:.2%}" if v is not None else "N/A"
```

All three callers in the patched file must use `_fmt_fnr(safety['urgent_fnr'])`.

**Tests required for urgency class validation:**
- `test_validate_urgency_classes_missing_urgent` — raises `ValueError` when `"urgent"` absent
- `test_validate_urgency_classes_missing_soon` — raises `ValueError` when `"soon"` absent  
- `test_validate_urgency_classes_missing_routine` — raises `ValueError` when `"routine"` absent
- `test_validate_urgency_classes_reordered` — returns correct indices for `["soon", "urgent", "routine"]`
- `test_compute_safety_metrics_zero_urgent_returns_none` — `urgent_fnr is None` when `urgent_total == 0`
- `test_compute_safety_metrics_normal_case` — correct values when all classes present

---

### 2.4 Explicit Test-Mode Commands

**Pre-promotion mode** (canonical still = `8dc38285...`, archive does not exist):

```powershell
# [READ-ONLY — safe to run now]
.\.venv\Scripts\python.exe -m pytest backend/tests/test_gold_split_integrity.py::TestPrePromotionIntegrity -v
.\.venv\Scripts\python.exe -m pytest backend/tests/test_gold_split_integrity.py::TestProposalDatasetStructure -v
.\.venv\Scripts\python.exe -m pytest backend/tests/test_gold_split_integrity.py::TestHistoricalArchiveLoaders -v
# NOTE: TestRQ2LeakagePreventionAndBehavior requires post-promotion file for tests
# that import evaluate_candidate_gold. Only test_rq2_split_selection_purity runs pre-promotion:
.\.venv\Scripts\python.exe -m pytest backend/tests/test_gold_split_integrity.py::TestRQ2LeakagePreventionAndBehavior::test_rq2_split_selection_purity -v
.\.venv\Scripts\python.exe -m pytest backend/tests/test_gold_split_integrity.py::TestRQ2LeakagePreventionAndBehavior::test_rq2_urgency_class_validation_rejects_missing_classes -v
.\.venv\Scripts\python.exe -m pytest backend/tests/test_gold_split_integrity.py::TestRQ2LeakagePreventionAndBehavior::test_rq2_safety_metrics_zero_urgent_cases_returns_none -v
```

**Expected pre-promotion results:**
- `TestPrePromotionIntegrity::test_pre_promotion_proposal_digest` → PASS (proposal = `60a9a6ee...`)
- `TestPrePromotionIntegrity::test_pre_promotion_canonical_baseline_is_untouched` → PASS (canonical = `8dc38285...`)
- `TestPostPromotionIntegrity` tests → all **FAIL** (canonical still = `8dc38285...`, archive absent) — this is correct and expected pre-promotion behavior; absence of skip ensures they never silently pass

**Post-promotion mode** (canonical = `60a9a6ee...`, archive = `8dc38285...`):

```powershell
# [WRITE-CAPABLE context — execute only after explicit authorization and promotion]
.\.venv\Scripts\python.exe -m pytest backend/tests/test_gold_split_integrity.py -v
```

**Expected post-promotion results:**
- `TestPrePromotionIntegrity::test_pre_promotion_canonical_baseline_is_untouched` → **FAIL** (correct: canonical changed)
- `TestPostPromotionIntegrity` all three → PASS
- All other classes → PASS

---

### 2.5 Safe Rollback — Preconditions Before Reversing Anything

**Critical precondition gap identified:** `data/proposals/leakage_resistant_split/strategy_b_code_changes.patch` does not exist yet. It must be **generated at promotion time** (as part of Step 3 below) by computing `git diff` between pre-promotion and post-code-patch states. Without it, `git apply -R` cannot be used for rollback.

**Rollback must never:**
- Use `git checkout .`, `git reset --hard`, or `git clean`
- Overwrite any file that differs from the expected Strategy B version before verifying the diff
- Delete the historical archive
- Restore the manifest before verifying the baseline manifest snapshot exists and matches

**Rollback must verify before each step:**
1. `strategy_b_code_changes.patch` exists and can be applied in reverse (`git apply -R --check`)
2. Each patched file matches its post-Strategy-B state (not Patches 1–3 baseline) before reversal
3. Historical archive exists and matches `8dc38285...` before restoring canonical
4. External snapshot manifest copy exists and matches `28e50086...` before restoring manifest
5. After reversal, `git diff` SHA-256 = `624b337d...` and `git diff --cached` is empty
6. After reversal, canonical = `8dc38285...`, manifest = `28e50086...`, archive still present
7. 222 tests pass

---

## 3. Complete Proposed Diff (Not Applied — Revision 5)

```diff
diff --git a/backend/eval/tools/make_manifest.py b/backend/eval/tools/make_manifest.py
--- a/backend/eval/tools/make_manifest.py
+++ b/backend/eval/tools/make_manifest.py
@@ -151,6 +151,9 @@ def make_manifest() -> dict[str, Any]:
         "thresholds": THRESHOLDS,
         "files_sha256": {
+            "data/queries/gold_scripted_candidate.jsonl": sha256_file(
+                PROJECT_ROOT / "data" / "queries" / "gold_scripted_candidate.jsonl"
+            ),
             "data/queries/gold_synthetic_pilot_labels_sealed.csv": sha256_file(

diff --git a/backend/scripts/build_pooled_relevance.py b/backend/scripts/build_pooled_relevance.py
--- a/backend/scripts/build_pooled_relevance.py
+++ b/backend/scripts/build_pooled_relevance.py
@@ -14,6 +14,7 @@
 import csv
+import hashlib
 import json
 import pickle
 import random
@@ -29,7 +30,26 @@
-CANDIDATES_QUERY_PATH = PROJECT_ROOT / "data" / "queries" / "gold_scripted_candidate.jsonl"
+HISTORICAL_CANDIDATES_PATH = (
+    PROJECT_ROOT / "data" / "queries" / "archive"
+    / "gold_scripted_candidate_legacy_leaked_8dc38285.jsonl"
+)
+EXPECTED_HISTORICAL_SHA256 = "8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1"
+
+
+def get_verified_historical_dataset_path() -> Path:
+    """Fail-closed loader: raises FileNotFoundError or ValueError on any mismatch."""
+    if not HISTORICAL_CANDIDATES_PATH.exists():
+        raise FileNotFoundError(
+            f"Historical candidate archive missing: {HISTORICAL_CANDIDATES_PATH}. "
+            "Fail-closed: refusing to fall back to canonical candidate dataset."
+        )
+    digest = hashlib.sha256(HISTORICAL_CANDIDATES_PATH.read_bytes()).hexdigest()
+    if digest != EXPECTED_HISTORICAL_SHA256:
+        raise ValueError(
+            f"Historical candidate archive digest mismatch: "
+            f"got {digest}, expected {EXPECTED_HISTORICAL_SHA256}. Fail-closed."
+        )
+    return HISTORICAL_CANDIDATES_PATH
+
@@ -71,4 +91,5 @@
-    with open(CANDIDATES_QUERY_PATH, "r", encoding="utf-8") as f:
+    historical_path = get_verified_historical_dataset_path()
+    with open(historical_path, "r", encoding="utf-8") as f:

diff --git a/backend/scripts/evaluate_classifiers_rq2.py b/backend/scripts/evaluate_classifiers_rq2.py
--- a/backend/scripts/evaluate_classifiers_rq2.py
+++ b/backend/scripts/evaluate_classifiers_rq2.py
@@ -68,25 +68,59 @@
 def compute_safety_metrics(y_true: list[str], y_pred: list[str]) -> dict[str, Any]:
     """
     Computes High False-Negative Rate, High-to-Low Under-triage, and FP escalation.
+    When urgent_total == 0, urgent_fnr and urgent_fnr_wilson_95ci are None (not 0.0).
+    All callers must use _fmt_fnr() to format the nullable urgent_fnr field.
     """
     urgent_total = sum(1 for y in y_true if y == "urgent")
     urgent_fn = sum(1 for yt, yp in zip(y_true, y_pred) if yt == "urgent" and yp != "urgent")
     urgent_to_routine = sum(1 for yt, yp in zip(y_true, y_pred) if yt == "urgent" and yp == "routine")
     routine_to_urgent = sum(1 for yt, yp in zip(y_true, y_pred) if yt == "routine" and yp == "urgent")
     routine_total = sum(1 for y in y_true if y == "routine")

-    fnr = (urgent_fn / urgent_total) if urgent_total > 0 else 0.0
-    fnr_ci = wilson_score_interval(urgent_fn, urgent_total)
-    fp_escalation_rate = (routine_to_urgent / routine_total) if routine_total > 0 else 0.0
-    fp_ci = wilson_score_interval(routine_to_urgent, routine_total)
+    fnr: float | None = round(urgent_fn / urgent_total, 4) if urgent_total > 0 else None
+    fnr_ci = wilson_score_interval(urgent_fn, urgent_total) if urgent_total > 0 else None
+    fp_escalation_rate: float | None = (
+        round(routine_to_urgent / routine_total, 4) if routine_total > 0 else None
+    )
+    fp_ci = wilson_score_interval(routine_to_urgent, routine_total) if routine_total > 0 else None

     return {
         "urgent_total": urgent_total,
         "urgent_false_negatives": urgent_fn,
-        "urgent_fnr": round(float(fnr), 4),
+        "urgent_fnr": fnr,
         "urgent_fnr_wilson_95ci": fnr_ci,
         "high_to_low_under_triage_count": urgent_to_routine,
         "false_positive_escalation_count": routine_to_urgent,
-        "false_positive_escalation_rate": round(float(fp_escalation_rate), 4),
+        "false_positive_escalation_rate": fp_escalation_rate,
         "false_positive_escalation_wilson_95ci": fp_ci,
     }


+def _fmt_fnr(v: float | None) -> str:
+    """Safe formatter for nullable urgent_fnr values."""
+    return f"{v:.2%}" if v is not None else "N/A"
+
+
+def _validate_urgency_classes(classes: list[str]) -> tuple[int, int]:
+    """
+    Returns (urgent_idx, soon_idx) or raises ValueError if any required class is missing.
+    Replaces the unsafe 'else 0 / else 1' fallback pattern that silently mis-routes urgency.
+    """
+    required = {"urgent", "soon", "routine"}
+    missing = required - set(classes)
+    if missing:
+        raise ValueError(
+            f"Urgency classifier missing required classes: {missing}. Got: {classes}."
+        )
+    return classes.index("urgent"), classes.index("soon")
+
+
 def evaluate_candidate_gold(
     intent_clf: Any,
     urgency_clf: Any,
     embedder: "SentenceTransformer",
     candidate_path: Path,
     tau_high: float = 0.25,
     tau_soon: float = 0.30,
 ) -> dict[str, Any]:
     """
     Evaluates classifiers strictly on candidate gold splits.
-    Held-out benchmark: split == 'test' (N=351).
-    Diagnostic reference: split == 'dev' (N=149).
+    Held-out benchmark: strictly split == 'test' (N=351).
+    Diagnostic reference: strictly split == 'dev' (N=149), kept separate from test.
+    Raises ValueError if urgency classifier lacks required classes.
     """
     test_texts, test_intents, test_urgencies = load_split(candidate_path, "test")
     dev_texts, dev_intents, dev_urgencies = load_split(candidate_path, "dev")

     X_test = embedder.encode(test_texts, normalize_embeddings=True, show_progress_bar=False)
     X_dev = embedder.encode(dev_texts, normalize_embeddings=True, show_progress_bar=False)

-    urg_classes = list(urgency_clf.classes_)
-    u_idx = urg_classes.index("urgent") if "urgent" in urg_classes else 0
-    s_idx = urg_classes.index("soon") if "soon" in urg_classes else 1
+    urg_classes = list(urgency_clf.classes_)
+    u_idx, s_idx = _validate_urgency_classes(urg_classes)

     def _pred_urg(X):
         probs = urgency_clf.predict_proba(X)
         preds = []
         for p in probs:
             if p[u_idx] >= tau_high:
                 preds.append("urgent")
             elif p[s_idx] >= tau_soon:
                 preds.append("soon")
             else:
                 preds.append("routine")
         return preds

     test_intent_preds = intent_clf.predict(X_test)
     test_urg_preds = _pred_urg(X_test)
     test_intent_f1 = f1_score(test_intents, test_intent_preds, average="macro", zero_division=0)
     test_urg_f1 = f1_score(test_urgencies, test_urg_preds, average="macro", zero_division=0)
     test_safety = compute_safety_metrics(test_urgencies, test_urg_preds)

     dev_intent_preds = intent_clf.predict(X_dev)
     dev_urg_preds = _pred_urg(X_dev)
     dev_intent_f1 = f1_score(dev_intents, dev_intent_preds, average="macro", zero_division=0)
     dev_urg_f1 = f1_score(dev_urgencies, dev_urg_preds, average="macro", zero_division=0)
     dev_safety = compute_safety_metrics(dev_urgencies, dev_urg_preds)

     return {
         "candidate_gold_heldout_test_evaluation": {
             "sample_size": len(test_texts),
             "split": "test",
             "intent_macro_f1": round(float(test_intent_f1), 4),
             "urgency_macro_f1": round(float(test_urg_f1), 4),
             "safety": test_safety,
         },
         "candidate_gold_dev_benchmark": {
             "sample_size": len(dev_texts),
             "split": "dev",
             "intent_macro_f1": round(float(dev_intent_f1), 4),
             "urgency_macro_f1": round(float(dev_urg_f1), 4),
             "safety": dev_safety,
         },
     }


 def run_rq2_benchmark():
@@ -101,9 +159,10 @@
     train_texts, train_intents, train_urgencies = load_split(SILVER_PATH, "train")
     dev_texts, dev_intents, dev_urgencies = load_split(SILVER_PATH, "dev")
     test_texts, test_intents, test_urgencies = load_split(SILVER_PATH, "test")
-    cand_texts, cand_intents, cand_urgencies = load_split(CANDIDATE_PATH)
-    print(f"Data Splits: Train={len(train_texts)}, Dev={len(dev_texts)}, Test={len(test_texts)}, CandidateGold={len(cand_texts)}")
+    print(f"Data Splits: Silver Train={len(train_texts)}, Dev={len(dev_texts)}, Test={len(test_texts)}")
@@ -140,7 +199,6 @@
     X_train = embedder.encode(train_texts, normalize_embeddings=True, show_progress_bar=False)
     X_dev   = embedder.encode(dev_texts,   normalize_embeddings=True, show_progress_bar=False)
     X_test  = embedder.encode(test_texts,  normalize_embeddings=True, show_progress_bar=False)
-    X_cand  = embedder.encode(cand_texts,  normalize_embeddings=True, show_progress_bar=False)
@@ -154,8 +213,8 @@
     bge_urgency.fit(X_train, train_urgencies)
     urg_classes = list(bge_urgency.classes_)
-    u_idx = urg_classes.index("urgent") if "urgent" in urg_classes else 0
-    s_idx = urg_classes.index("soon") if "soon" in urg_classes else 1
+    u_idx, s_idx = _validate_urgency_classes(urg_classes)
@@ -178,7 +237,7 @@
     bge_safety = compute_safety_metrics(test_urgencies, bge_urgency_test_preds)
-    print(f"  BGE High FNR:  {bge_safety['urgent_fnr']:.2%} (Wilson 95% CI: {bge_safety['urgent_fnr_wilson_95ci']})")
+    print(f"  BGE High FNR:  {_fmt_fnr(bge_safety['urgent_fnr'])} (Wilson 95% CI: {bge_safety['urgent_fnr_wilson_95ci']})")
@@ -127,4 +131,4 @@
     tfidf_safety = compute_safety_metrics(test_urgencies, list(tfidf_urgency_test_preds))
-    print(f"  TF-IDF High FNR: {tfidf_safety['urgent_fnr']:.2%} (Wilson 95% CI: {tfidf_safety['urgent_fnr_wilson_95ci']})")
+    print(f"  TF-IDF High FNR: {_fmt_fnr(tfidf_safety['urgent_fnr'])} (Wilson 95% CI: {tfidf_safety['urgent_fnr_wilson_95ci']})")
@@ -200,18 +258,26 @@
-    cand_intent_preds = bge_intent.predict(X_cand)
-    cand_urgency_preds = predict_bge_urgency(X_cand)
-    cand_intent_f1 = f1_score(cand_intents, cand_intent_preds, average="macro", zero_division=0)
-    cand_urgency_f1 = f1_score(cand_urgencies, cand_urgency_preds, average="macro", zero_division=0)
-    cand_safety = compute_safety_metrics(cand_urgencies, cand_urgency_preds)
-    print("\n--- Evaluation on Candidate Gold Set (500 queries) ---")
-    print(f"  Candidate Gold Intent Macro-F1:  {cand_intent_f1:.4f}")
-    print(f"  Candidate Gold Urgency Macro-F1: {cand_urgency_f1:.4f}")
-    print(f"  Candidate High FNR: {cand_safety['urgent_fnr']:.2%} (Wilson 95% CI: {cand_safety['urgent_fnr_wilson_95ci']})")
-    print(f"  Candidate High-to-Low Under-triage: {cand_safety['high_to_low_under_triage_count']}")
-    print(f"  Silver-vs-Candidate Gap (Intent):  {bge_intent_test_f1 - cand_intent_f1:+.4f}")
-    print(f"  Silver-vs-Candidate Gap (Urgency): {bge_urgency_test_f1 - cand_urgency_f1:+.4f}")
+    cand_results = evaluate_candidate_gold(
+        bge_intent, bge_urgency, embedder, CANDIDATE_PATH, tau_high, tau_soon
+    )
+    cand_test = cand_results["candidate_gold_heldout_test_evaluation"]
+    cand_dev  = cand_results["candidate_gold_dev_benchmark"]
+    print(f"\n--- Final Held-out Benchmark: Candidate Gold Test Split ({cand_test['sample_size']} queries) ---")
+    print(f"  Candidate Test Intent Macro-F1:  {cand_test['intent_macro_f1']:.4f}")
+    print(f"  Candidate Test Urgency Macro-F1: {cand_test['urgency_macro_f1']:.4f}")
+    print(f"  Candidate Test High FNR:         {_fmt_fnr(cand_test['safety']['urgent_fnr'])} (Wilson 95% CI: {cand_test['safety']['urgent_fnr_wilson_95ci']})")
+    print(f"  Candidate Test High-to-Low Under-triage: {cand_test['safety']['high_to_low_under_triage_count']}")
+    print(f"  Silver-vs-Candidate Test Gap (Intent):   {bge_intent_test_f1 - cand_test['intent_macro_f1']:+.4f}")
+    print(f"  Silver-vs-Candidate Test Gap (Urgency):  {bge_urgency_test_f1 - cand_test['urgency_macro_f1']:+.4f}")
+    print(f"\n--- Diagnostic Reference: Candidate Gold Dev Split ({cand_dev['sample_size']} queries) ---")
+    print(f"  Candidate Dev Intent Macro-F1:   {cand_dev['intent_macro_f1']:.4f}")
+    print(f"  Candidate Dev Urgency Macro-F1:  {cand_dev['urgency_macro_f1']:.4f}")
+    print(f"  Candidate Dev High FNR:          {_fmt_fnr(cand_dev['safety']['urgent_fnr'])} [NOTE: 0 urgent cases in dev split]")
@@ -231,14 +297,24 @@
-        "candidate_gold_evaluation": {
-            "sample_size": len(cand_texts),
-            "intent_macro_f1": round(float(cand_intent_f1), 4),
-            "urgency_macro_f1": round(float(cand_urgency_f1), 4),
-            "safety": cand_safety,
-            "silver_vs_candidate_intent_gap": round(float(bge_intent_test_f1 - cand_intent_f1), 4),
-            "silver_vs_candidate_urgency_gap": round(float(bge_urgency_test_f1 - cand_urgency_f1), 4),
+        "candidate_gold_heldout_test_evaluation": {
+            "sample_size": cand_test["sample_size"],
+            "split": "test",
+            "intent_macro_f1": cand_test["intent_macro_f1"],
+            "urgency_macro_f1": cand_test["urgency_macro_f1"],
+            "safety": cand_test["safety"],
+            "silver_vs_candidate_intent_gap": round(float(bge_intent_test_f1 - cand_test["intent_macro_f1"]), 4),
+            "silver_vs_candidate_urgency_gap": round(float(bge_urgency_test_f1 - cand_test["urgency_macro_f1"]), 4),
+        },
+        "candidate_gold_dev_benchmark": {
+            "sample_size": cand_dev["sample_size"],
+            "split": "dev",
+            "intent_macro_f1": cand_dev["intent_macro_f1"],
+            "urgency_macro_f1": cand_dev["urgency_macro_f1"],
+            "safety": cand_dev["safety"],
         },

diff --git a/backend/scripts/export_annotation_template.py b/backend/scripts/export_annotation_template.py
--- a/backend/scripts/export_annotation_template.py
+++ b/backend/scripts/export_annotation_template.py
@@ -9,4 +9,5 @@
 import csv
+import hashlib
 import json
 from pathlib import Path

-PROJECT_ROOT = Path(__file__).resolve().parents[2]
-CANDIDATE_PATH = PROJECT_ROOT / "data" / "queries" / "gold_scripted_candidate.jsonl"
-OUTPUT_CSV_PATH = PROJECT_ROOT / "data" / "queries" / "annotation_template_150.csv"
+PROJECT_ROOT = Path(__file__).resolve().parents[2]
+HISTORICAL_CANDIDATE_PATH = (
+    PROJECT_ROOT / "data" / "queries" / "archive"
+    / "gold_scripted_candidate_legacy_leaked_8dc38285.jsonl"
+)
+EXPECTED_HISTORICAL_SHA256 = "8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1"
+OUTPUT_CSV_PATH = PROJECT_ROOT / "data" / "queries" / "annotation_template_150.csv"
+
+
+def get_verified_historical_candidate_path() -> Path:
+    """Fail-closed: raises FileNotFoundError or ValueError on any mismatch."""
+    if not HISTORICAL_CANDIDATE_PATH.exists():
+        raise FileNotFoundError(
+            f"Historical candidate archive missing: {HISTORICAL_CANDIDATE_PATH}. "
+            "Fail-closed: refusing to fall back to canonical candidate dataset."
+        )
+    digest = hashlib.sha256(HISTORICAL_CANDIDATE_PATH.read_bytes()).hexdigest()
+    if digest != EXPECTED_HISTORICAL_SHA256:
+        raise ValueError(
+            f"Historical candidate archive digest mismatch: "
+            f"got {digest}, expected {EXPECTED_HISTORICAL_SHA256}. Fail-closed."
+        )
+    return HISTORICAL_CANDIDATE_PATH

 def export_template(count: int = 150):
     OUTPUT_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
     queries = []
-    if CANDIDATE_PATH.exists():
-        with open(CANDIDATE_PATH, "r", encoding="utf-8") as f:
-            for line in f:
-                if line.strip():
-                    queries.append(json.loads(line))
+    candidate_path = get_verified_historical_candidate_path()
+    with open(candidate_path, "r", encoding="utf-8") as f:
+        for line in f:
+            if line.strip():
+                queries.append(json.loads(line))

diff --git a/backend/scripts/train_classifiers.py b/backend/scripts/train_classifiers.py
--- a/backend/scripts/train_classifiers.py
+++ b/backend/scripts/train_classifiers.py
@@ -109,6 +109,6 @@
-    urgent_idx = urgency_classes.index("urgent") if "urgent" in urgency_classes else 0
-    soon_idx   = urgency_classes.index("soon")   if "soon"   in urgency_classes else 1
-    routine_idx = urgency_classes.index("routine") if "routine" in urgency_classes else 2
+    # NOTE: urgency class validation intentionally deferred — train_classifiers trains on
+    # silver.jsonl which is known to contain all three classes. A missing-class error here
+    # would indicate a data preparation fault upstream.
+    urgent_idx = urgency_classes.index("urgent")
+    soon_idx   = urgency_classes.index("soon")
+    routine_idx = urgency_classes.index("routine")
@@ -143,7 +143,7 @@
-    gold_texts, gold_intents, gold_urgencies = load_dataset_split(GOLD_PATH)
+    gold_texts, gold_intents, gold_urgencies = load_dataset_split(GOLD_PATH, split_filter="dev")
     if gold_texts:
-        print(f"\n[4b] Evaluating on Human-Annotated Gold Dataset ({len(gold_texts)} queries)...")
+        print(f"\n[4b] Evaluating on Human-Annotated Gold Dev Dataset ({len(gold_texts)} queries)...")
@@ -201,8 +201,8 @@
-        "gold_intent_macro_f1":   round(float(gold_intent_f1), 4) if gold_texts else None,
-        "gold_urgency_macro_f1":  round(float(gold_urgency_f1), 4) if gold_texts else None,
+        "gold_dev_intent_macro_f1":  round(float(gold_intent_f1), 4) if gold_texts else None,
+        "gold_dev_urgency_macro_f1": round(float(gold_urgency_f1), 4) if gold_texts else None,
```

---

## 4. Proposed Test File (Full, Revision 5)

> **Import dependency note:** Tests in `TestRQ2LeakagePreventionAndBehavior` that call `evaluate_candidate_gold`, `_validate_urgency_classes`, or `_fmt_fnr` can only import successfully **after** the Strategy B code diff is applied to `evaluate_classifiers_rq2.py`. The pre-promotion test commands above account for this; post-promotion runs the full class.

```python
"""
backend/tests/test_gold_split_integrity.py

Strategy B regression suite: structural integrity, two-mode digest checks,
fail-closed historical loaders, urgency class validation, and RQ2 isolation.

PRE-PROMOTION MODE (canonical still == EXPECTED_HISTORICAL_SHA256):
  pytest backend/tests/test_gold_split_integrity.py::TestPrePromotionIntegrity -v
  pytest backend/tests/test_gold_split_integrity.py::TestProposalDatasetStructure -v
  pytest backend/tests/test_gold_split_integrity.py::TestHistoricalArchiveLoaders -v
  pytest backend/tests/test_gold_split_integrity.py::TestRQ2LeakagePreventionAndBehavior::test_rq2_split_selection_purity -v
  pytest backend/tests/test_gold_split_integrity.py::TestRQ2LeakagePreventionAndBehavior::test_rq2_urgency_class_validation_rejects_missing_classes -v
  pytest backend/tests/test_gold_split_integrity.py::TestRQ2LeakagePreventionAndBehavior::test_rq2_safety_metrics_zero_urgent_cases_returns_none -v

POST-PROMOTION MODE (canonical == EXPECTED_LEAKAGE_FREE_SHA256, archive present):
  pytest backend/tests/test_gold_split_integrity.py -v
"""
import ast
import hashlib
import json
from pathlib import Path
import pytest

from backend.eval.config import DATASET_PATHS

# ---------------------------------------------------------------------------
# Post-promotion imports (will ImportError pre-promotion on current codebase)
# ---------------------------------------------------------------------------
try:
    from backend.scripts.evaluate_classifiers_rq2 import (
        _fmt_fnr,
        _validate_urgency_classes,
        compute_safety_metrics,
        evaluate_candidate_gold,
        load_split,
    )
    _RQ2_EXTENDED_AVAILABLE = True
except ImportError:
    # evaluate_candidate_gold, _fmt_fnr, _validate_urgency_classes not yet in codebase.
    # Pre-promotion: only load_split and compute_safety_metrics are available.
    from backend.scripts.evaluate_classifiers_rq2 import (
        compute_safety_metrics,
        load_split,
    )
    _RQ2_EXTENDED_AVAILABLE = False

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROPOSAL_DATASET_PATH = (
    PROJECT_ROOT / "data" / "proposals" / "leakage_resistant_split"
    / "gold_scripted_candidate_proposal.jsonl"
)
CANONICAL_DATASET_PATH = DATASET_PATHS["gold_candidate"]
EXPECTED_LEAKAGE_FREE_SHA256 = "60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e"
HISTORICAL_ARCHIVE_PATH = (
    PROJECT_ROOT / "data" / "queries" / "archive"
    / "gold_scripted_candidate_legacy_leaked_8dc38285.jsonl"
)
EXPECTED_HISTORICAL_SHA256 = "8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1"

_requires_extended_rq2 = pytest.mark.skipif(
    not _RQ2_EXTENDED_AVAILABLE,
    reason="evaluate_candidate_gold/_validate_urgency_classes not yet in codebase (pre-promotion)",
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def proposal_records():
    """Loads from staging path only — never from canonical path."""
    assert PROPOSAL_DATASET_PATH.exists(), f"Proposal dataset not found: {PROPOSAL_DATASET_PATH}"
    with open(PROPOSAL_DATASET_PATH, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@pytest.fixture(scope="module")
def canonical_records():
    """Loads from canonical path only — never from proposal path."""
    assert CANONICAL_DATASET_PATH.exists(), f"Canonical dataset not found: {CANONICAL_DATASET_PATH}"
    with open(CANONICAL_DATASET_PATH, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@pytest.fixture
def verified_historical_archive_file(tmp_path):
    """
    Sources exact historical bytes (SHA-256: 8dc38285...) for loader tests.
    Checks archive path first, then pre-promotion canonical path.
    Fails with pytest.fail — not pytest.skip — if neither source has correct digest.
    Never monkeypatches EXPECTED_HISTORICAL_SHA256.
    """
    for source in (HISTORICAL_ARCHIVE_PATH, CANONICAL_DATASET_PATH):
        if source.exists():
            data = source.read_bytes()
            if hashlib.sha256(data).hexdigest() == EXPECTED_HISTORICAL_SHA256:
                temp = tmp_path / "verified_historical.jsonl"
                temp.write_bytes(data)
                return temp
    pytest.fail(
        f"Prerequisite missing: no file with digest {EXPECTED_HISTORICAL_SHA256} found at "
        f"{HISTORICAL_ARCHIVE_PATH} or {CANONICAL_DATASET_PATH}. "
        "Cannot test historical loader valid path without real baseline bytes."
    )


# ---------------------------------------------------------------------------
# Section B: Pre-Promotion Integrity
# ---------------------------------------------------------------------------

class TestPrePromotionIntegrity:
    """Bound to pre-promotion state. TestPostPromotionIntegrity tests are expected to FAIL here."""

    def test_pre_promotion_proposal_digest(self):
        """Proposal file matches EXPECTED_LEAKAGE_FREE_SHA256."""
        assert PROPOSAL_DATASET_PATH.exists()
        digest = hashlib.sha256(PROPOSAL_DATASET_PATH.read_bytes()).hexdigest()
        assert digest == EXPECTED_LEAKAGE_FREE_SHA256, (
            f"Proposal staging digest mismatch: got {digest}"
        )

    def test_pre_promotion_canonical_baseline_is_untouched(self):
        """Canonical file matches EXPECTED_HISTORICAL_SHA256 (not yet promoted)."""
        assert CANONICAL_DATASET_PATH.exists()
        digest = hashlib.sha256(CANONICAL_DATASET_PATH.read_bytes()).hexdigest()
        assert digest == EXPECTED_HISTORICAL_SHA256, (
            f"Canonical file was modified prematurely: got {digest}, "
            f"expected historical baseline {EXPECTED_HISTORICAL_SHA256}"
        )


# ---------------------------------------------------------------------------
# Section C: Post-Promotion Integrity (expected to FAIL pre-promotion)
# ---------------------------------------------------------------------------

class TestPostPromotionIntegrity:
    """All three tests must PASS post-promotion. No pytest.skip in any assertion."""

    def test_post_promotion_canonical_candidate_digest(self):
        """Canonical file == EXPECTED_LEAKAGE_FREE_SHA256 after promotion."""
        assert CANONICAL_DATASET_PATH.exists()
        digest = hashlib.sha256(CANONICAL_DATASET_PATH.read_bytes()).hexdigest()
        assert digest == EXPECTED_LEAKAGE_FREE_SHA256, (
            f"Post-promotion canonical digest failure: got {digest}"
        )

    def test_post_promotion_historical_archive_immutability(self):
        """Historical archive exists and matches EXPECTED_HISTORICAL_SHA256."""
        assert HISTORICAL_ARCHIVE_PATH.exists(), (
            f"Historical archive missing: {HISTORICAL_ARCHIVE_PATH}"
        )
        digest = hashlib.sha256(HISTORICAL_ARCHIVE_PATH.read_bytes()).hexdigest()
        assert digest == EXPECTED_HISTORICAL_SHA256, (
            f"Historical archive digest mismatch: got {digest}"
        )

    def test_post_promotion_manifest_registers_promoted_sha(self):
        """docs/eval_manifest.json registers gold_scripted_candidate.jsonl == EXPECTED_LEAKAGE_FREE_SHA256."""
        manifest_path = PROJECT_ROOT / "docs" / "eval_manifest.json"
        assert manifest_path.exists()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        registered = manifest.get("files_sha256", {}).get(
            "data/queries/gold_scripted_candidate.jsonl"
        )
        assert registered == EXPECTED_LEAKAGE_FREE_SHA256, (
            f"Manifest registration mismatch: got {registered}"
        )


# ---------------------------------------------------------------------------
# Section D: Proposal Dataset Structural & Cluster Invariants
# (All use proposal_records fixture — never canonical_records)
# ---------------------------------------------------------------------------

class TestProposalDatasetStructure:

    def test_proposal_total_count_and_unique_ids(self, proposal_records):
        assert len(proposal_records) == 500
        ids = [r["query_id"] for r in proposal_records]
        assert len(set(ids)) == 500
        assert set(ids) == {f"G-{i:04d}" for i in range(1, 501)}

    def test_proposal_split_proportions_and_disjointness(self, proposal_records):
        dev_ids  = {r["query_id"] for r in proposal_records if r.get("split") == "dev"}
        test_ids = {r["query_id"] for r in proposal_records if r.get("split") == "test"}
        assert len(dev_ids) == 149
        assert len(test_ids) == 351
        assert dev_ids.isdisjoint(test_ids)
        assert (dev_ids | test_ids) == {r["query_id"] for r in proposal_records}

    def test_proposal_field_completeness_and_clusters(self, proposal_records):
        valid_intents = {
            "general_health_info", "lab_result_query", "symptom_report",
            "medication_query", "followup_appointment", "unsupported",
        }
        for r in proposal_records:
            assert r["split"] in ("dev", "test")
            assert r["cluster_id"].startswith("CLUST-")
            assert r["cluster_size"] > 0
            assert r["intent_label"] in valid_intents
            assert r["urgency_label"] in {"routine", "soon", "urgent"}

    def test_proposal_zero_cluster_leakage(self, proposal_records):
        cluster_splits: dict[str, set] = {}
        for r in proposal_records:
            cluster_splits.setdefault(r["cluster_id"], set()).add(r["split"])
        spanning = {k: v for k, v in cluster_splits.items() if len(v) > 1}
        assert spanning == {}, f"Clusters spanning dev and test: {spanning}"
        assert len(cluster_splits) == 34
        assert sum(1 for v in cluster_splits.values() if "dev" in v) == 11
        assert sum(1 for v in cluster_splits.values() if "test" in v) == 23

    def test_proposal_cluster_partition_counts(self, proposal_records):
        dev_clusters  = {r["cluster_id"] for r in proposal_records if r["split"] == "dev"}
        test_clusters = {r["cluster_id"] for r in proposal_records if r["split"] == "test"}
        assert dev_clusters.isdisjoint(test_clusters)
        assert len(dev_clusters) == 11
        assert len(test_clusters) == 23


# ---------------------------------------------------------------------------
# Section E: Production Historical Loaders Fail-Closed
# ---------------------------------------------------------------------------

class TestHistoricalArchiveLoaders:

    def test_build_pooled_relevance_missing_archive(self, monkeypatch, tmp_path):
        import backend.scripts.build_pooled_relevance as bpr
        monkeypatch.setattr(bpr, "HISTORICAL_CANDIDATES_PATH", tmp_path / "missing.jsonl")
        with pytest.raises(FileNotFoundError, match="Fail-closed"):
            bpr.get_verified_historical_dataset_path()

    def test_build_pooled_relevance_digest_mismatch(self, monkeypatch, tmp_path):
        import backend.scripts.build_pooled_relevance as bpr
        bad = tmp_path / "corrupt.jsonl"
        bad.write_bytes(b"corrupted")
        monkeypatch.setattr(bpr, "HISTORICAL_CANDIDATES_PATH", bad)
        with pytest.raises(ValueError, match="digest mismatch"):
            bpr.get_verified_historical_dataset_path()

    def test_build_pooled_relevance_valid_archive(self, monkeypatch, verified_historical_archive_file):
        """Does NOT monkeypatch EXPECTED_HISTORICAL_SHA256."""
        import backend.scripts.build_pooled_relevance as bpr
        monkeypatch.setattr(bpr, "HISTORICAL_CANDIDATES_PATH", verified_historical_archive_file)
        result = bpr.get_verified_historical_dataset_path()
        assert result == verified_historical_archive_file

    def test_export_annotation_template_missing_archive(self, monkeypatch, tmp_path):
        import backend.scripts.export_annotation_template as eat
        monkeypatch.setattr(eat, "HISTORICAL_CANDIDATE_PATH", tmp_path / "missing.jsonl")
        with pytest.raises(FileNotFoundError, match="Fail-closed"):
            eat.get_verified_historical_candidate_path()

    def test_export_annotation_template_digest_mismatch(self, monkeypatch, tmp_path):
        import backend.scripts.export_annotation_template as eat
        bad = tmp_path / "corrupt.jsonl"
        bad.write_bytes(b"corrupted")
        monkeypatch.setattr(eat, "HISTORICAL_CANDIDATE_PATH", bad)
        with pytest.raises(ValueError, match="digest mismatch"):
            eat.get_verified_historical_candidate_path()

    def test_export_annotation_template_valid_archive(self, monkeypatch, verified_historical_archive_file):
        """Does NOT monkeypatch EXPECTED_HISTORICAL_SHA256."""
        import backend.scripts.export_annotation_template as eat
        monkeypatch.setattr(eat, "HISTORICAL_CANDIDATE_PATH", verified_historical_archive_file)
        result = eat.get_verified_historical_candidate_path()
        assert result == verified_historical_archive_file


# ---------------------------------------------------------------------------
# Section F: RQ2 Isolation — Split Selection, Urgency Validation, Safety Metrics
# ---------------------------------------------------------------------------

class TestRQ2LeakagePreventionAndBehavior:

    # --- Pre-promotion safe tests (use only load_split and compute_safety_metrics) ---

    def test_rq2_split_selection_purity(self):
        """Runs pre-promotion. Verifies load_split on the proposal file."""
        test_texts, _, test_urg = load_split(PROPOSAL_DATASET_PATH, "test")
        dev_texts,  _, dev_urg  = load_split(PROPOSAL_DATASET_PATH, "dev")
        assert len(test_texts) == 351
        assert len(dev_texts) == 149
        assert set(test_texts).isdisjoint(set(dev_texts))

    def test_rq2_safety_metrics_zero_urgent_cases_returns_none(self):
        """Runs pre-promotion. urgent_fnr must be None (not 0.0) when no urgent ground-truth."""
        metrics = compute_safety_metrics(
            y_true=["routine", "routine", "soon"],
            y_pred=["routine", "soon", "routine"],
        )
        assert metrics["urgent_total"] == 0
        assert metrics["urgent_fnr"] is None, (
            f"Expected None for urgent_fnr with zero urgent cases, got {metrics['urgent_fnr']}"
        )
        assert metrics["urgent_fnr_wilson_95ci"] is None

    def test_rq2_safety_metrics_normal_case(self):
        """Runs pre-promotion. Verifies correct FNR with known inputs."""
        metrics = compute_safety_metrics(
            y_true=["urgent", "urgent", "urgent", "routine"],
            y_pred=["urgent", "routine", "routine", "routine"],
        )
        assert metrics["urgent_total"] == 3
        assert metrics["urgent_false_negatives"] == 2
        assert metrics["urgent_fnr"] == pytest.approx(2 / 3, abs=1e-4)
        assert metrics["urgent_fnr_wilson_95ci"] is not None

    # --- Post-promotion tests (require evaluate_candidate_gold, _validate_urgency_classes) ---

    @_requires_extended_rq2
    def test_rq2_urgency_class_validation_rejects_missing_urgent(self):
        with pytest.raises(ValueError, match="missing required classes"):
            _validate_urgency_classes(["routine", "soon"])

    @_requires_extended_rq2
    def test_rq2_urgency_class_validation_rejects_missing_soon(self):
        with pytest.raises(ValueError, match="missing required classes"):
            _validate_urgency_classes(["routine", "urgent"])

    @_requires_extended_rq2
    def test_rq2_urgency_class_validation_rejects_missing_routine(self):
        with pytest.raises(ValueError, match="missing required classes"):
            _validate_urgency_classes(["urgent", "soon"])

    @_requires_extended_rq2
    def test_rq2_urgency_class_validation_reordered_classes(self):
        """Reordered classes must return correct indices, not crash."""
        u_idx, s_idx = _validate_urgency_classes(["soon", "urgent", "routine"])
        assert u_idx == 1  # "urgent" is at position 1
        assert s_idx == 0  # "soon" is at position 0

    @_requires_extended_rq2
    def test_rq2_fmt_fnr_formats_float(self):
        assert _fmt_fnr(0.25) == "25.00%"

    @_requires_extended_rq2
    def test_rq2_fmt_fnr_returns_na_for_none(self):
        assert _fmt_fnr(None) == "N/A"

    @_requires_extended_rq2
    def test_rq2_evaluate_candidate_gold_report_separation(self):
        """
        Behavior-level test: evaluate_candidate_gold returns disjoint dicts.
        Uses mock classifiers with all three required urgency classes.
        Evidence type: BEHAVIORAL — verifies runtime call contract, not just AST.
        """
        import numpy as np

        CLASSES = ["routine", "soon", "urgent"]

        class MockClassifier:
            classes_ = np.array(CLASSES)
            def predict(self, X):
                return [CLASSES[0]] * len(X)
            def predict_proba(self, X):
                p = np.zeros((len(X), len(CLASSES)))
                p[:, 0] = 1.0
                return p

        class MockEmbedder:
            def encode(self, texts, **kwargs):
                return np.zeros((len(texts), 8))

        results = evaluate_candidate_gold(
            MockClassifier(), MockClassifier(), MockEmbedder(),
            PROPOSAL_DATASET_PATH, tau_high=0.25, tau_soon=0.30,
        )

        assert "candidate_gold_heldout_test_evaluation" in results
        assert "candidate_gold_dev_benchmark" in results
        assert results["candidate_gold_heldout_test_evaluation"]["sample_size"] == 351
        assert results["candidate_gold_heldout_test_evaluation"]["split"] == "test"
        assert results["candidate_gold_dev_benchmark"]["sample_size"] == 149
        assert results["candidate_gold_dev_benchmark"]["split"] == "dev"
        # Dev has 0 urgent cases — fnr must be None
        assert results["candidate_gold_dev_benchmark"]["safety"]["urgent_fnr"] is None

    @_requires_extended_rq2
    def test_rq2_evaluate_candidate_gold_rejects_missing_urgency_class(self):
        """
        Behavior-level test: evaluate_candidate_gold raises ValueError
        when urgency classifier lacks a required class.
        """
        import numpy as np

        class BadUrgencyClassifier:
            classes_ = np.array(["routine", "soon"])  # missing "urgent"
            def predict(self, X): return ["routine"] * len(X)
            def predict_proba(self, X):
                p = np.zeros((len(X), 2)); p[:, 0] = 1.0; return p

        class GoodIntentClassifier:
            classes_ = np.array(["general_health_info"])
            def predict(self, X): return ["general_health_info"] * len(X)
            def predict_proba(self, X):
                p = np.ones((len(X), 1)); return p

        class MockEmbedder:
            def encode(self, texts, **kwargs):
                return np.zeros((len(texts), 8))

        with pytest.raises(ValueError, match="missing required classes"):
            evaluate_candidate_gold(
                GoodIntentClassifier(), BadUrgencyClassifier(), MockEmbedder(),
                PROPOSAL_DATASET_PATH,
            )

    @_requires_extended_rq2
    def test_rq2_ast_fit_calls_use_only_training_data(self):
        """
        AST structural check: all .fit() calls in evaluate_classifiers_rq2.py
        use only variables whose name contains 'train'.
        EVIDENCE TYPE: STRUCTURAL (AST). Cannot verify runtime data identity.
        Behavioral tests above provide runtime evidence.
        """
        rq2_file = PROJECT_ROOT / "backend" / "scripts" / "evaluate_classifiers_rq2.py"
        tree = ast.parse(rq2_file.read_text(encoding="utf-8"))
        fit_calls = [
            f"{ast.unparse(n.func.value)}.fit({[ast.unparse(a) for a in n.args]})"
            for n in ast.walk(tree)
            if (isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "fit")
        ]
        assert len(fit_calls) == 4, f"Expected 4 .fit() calls, found: {fit_calls}"
        for call in fit_calls:
            assert "train" in call.lower(), f"fit() call may not use training data: {call}"
            assert "cand" not in call.lower(), f"candidate data in fit() call: {call}"

    @_requires_extended_rq2
    def test_rq2_thresholds_are_hardcoded_literals(self):
        """
        AST structural check: tau_high and tau_soon are assigned as literals (0.25, 0.30),
        not derived from candidate test labels.
        EVIDENCE TYPE: STRUCTURAL (AST). Proves no runtime tuning from test data.
        UNVERIFIED: original selection provenance of 0.25 / 0.30 is not in-repo documented.
        """
        rq2_file = PROJECT_ROOT / "backend" / "scripts" / "evaluate_classifiers_rq2.py"
        tree = ast.parse(rq2_file.read_text(encoding="utf-8"))
        found = any(
            isinstance(n, ast.Assign)
            and any("tau_high" in ast.unparse(t) for t in n.targets)
            and "0.25" in ast.unparse(n.value)
            and "0.30" in ast.unparse(n.value)
            for n in ast.walk(tree)
        )
        assert found, "Expected hardcoded 'tau_high, tau_soon = 0.25, 0.30' not found in AST"
```

---

## 5. Pre-Execution Read-Only Validation Commands

> [!NOTE]
> The commands below are purely read-only. They do not write, promote, patch, retrain, regenerate manifests, rebuild indexes, or modify PostgreSQL.

```powershell
# 1. Confirm Git baseline
git status --short
git log --oneline -1

# 2. Verify all dataset and manifest digests
.\.venv\Scripts\python.exe -c "
import hashlib
files = {
    'data/queries/gold_scripted_candidate.jsonl': '8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1',
    'data/proposals/leakage_resistant_split/gold_scripted_candidate_proposal.jsonl': '60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e',
    'docs/eval_manifest.json': '28e5008635337372a352c841512e0757d465aa8ecd520680341d977b90f83d3a',
    'backend/tests/test_classifier_intent_threshold.py': '33abac07f5e7738cea94a7233a463bce08a0b8632ca212cf7d06fbc8429ca8e5',
}
for path, expected in files.items():
    h = hashlib.sha256(open(path,'rb').read()).hexdigest()
    print(f'{'PASS' if h==expected else 'FAIL'} {path}')
"

# 3. Verify git diff fingerprint (Patches 1-3 intact, nothing staged)
.\.venv\Scripts\python.exe -c "
import subprocess, hashlib
d = subprocess.check_output(['git','diff'])
h = hashlib.sha256(d).hexdigest()
assert h == '624b337d10deeb4c0e5adbfb4486655c42d08d97a4e0284169284371124d58fb', f'Diff changed: {h}'
print('[OK] git diff SHA-256 matches pre-integration baseline')
cached = subprocess.check_output(['git','diff','--cached'])
assert cached == b'', f'Unexpected staged changes: {len(cached)} bytes'
print('[OK] git diff --cached is empty')
"

# 4. Verify historical archive does NOT yet exist (expected pre-promotion)
.\.venv\Scripts\python.exe -c "
from pathlib import Path
p = Path('data/queries/archive/gold_scripted_candidate_legacy_leaked_8dc38285.jsonl')
print('[OK] Historical archive absent (pre-promotion expected)' if not p.exists() else '[WARN] Archive already exists — verify digest before promotion')
"

# 5. Verify full test suite still passes 222 tests
.\.venv\Scripts\python.exe -m pytest -q --tb=short

# 6. Verify database row counts unchanged
.\.venv\Scripts\python.exe -c "
from backend.app.db.session import SessionLocal
from backend.app.db.models_v3 import Consultation, EvalRun
db = SessionLocal()
c, e = db.query(Consultation).count(), db.query(EvalRun).count()
db.close()
assert c == 2338 and e == 29, f'DB changed: {c} consultations, {e} eval_runs'
print(f'[OK] PostgreSQL unchanged: {c} consultations, {e} eval_runs')
"
```

---

## 6. Step-by-Step Execution Plan (Write-Capable — Do Not Execute Without Authorization)

> [!CAUTION]
> Every command block in this section writes files, promotes datasets, patches code, or regenerates manifests. **Do not run any of these commands until you have explicitly authorized execution.**

### Step 1: External Pre-Integration Snapshot
```powershell
# [WRITE — SNAPSHOT ONLY, EXTERNAL TO REPO]
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$snap = "$env:USERPROFILE\CarePilotAI-snapshots\pre_integration_$ts"
if (Test-Path $snap) { throw "Snapshot dir already exists: $snap. Aborting." }
New-Item -ItemType Directory -Path $snap -ErrorAction Stop

git status --short > "$snap\git_status_baseline.txt"
git diff > "$snap\git_diff_baseline.patch"
git diff --cached > "$snap\git_diff_cached_baseline.txt"
git ls-files --others --exclude-standard > "$snap\untracked_files_baseline.txt"

# Verify diff fingerprint
.\.venv\Scripts\python.exe -c "
import hashlib
h = hashlib.sha256(open(r'$snap\git_diff_baseline.patch','rb').read()).hexdigest()
assert h == '624b337d10deeb4c0e5adbfb4486655c42d08d97a4e0284169284371124d58fb', f'FATAL: diff changed: {h}'
cached = open(r'$snap\git_diff_cached_baseline.txt','rb').read()
assert cached.strip() == b'', f'FATAL: staged changes present: {len(cached)} bytes'
print('[OK] Diff fingerprints verified')
"

# Snapshot canonical dataset (verify before and after copy)
.\.venv\Scripts\python.exe -c "
import hashlib, shutil
src = 'data/queries/gold_scripted_candidate.jsonl'
dst = r'$snap\gold_scripted_candidate_CANONICAL_BASELINE.jsonl'
h = hashlib.sha256(open(src,'rb').read()).hexdigest()
assert h == '8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1', f'FATAL: canonical changed: {h}'
shutil.copy2(src, dst)
h2 = hashlib.sha256(open(dst,'rb').read()).hexdigest()
assert h == h2, 'FATAL: canonical copy mismatch'
print('[OK] Canonical dataset snapshot verified')
"

# Snapshot eval manifest
.\.venv\Scripts\python.exe -c "
import hashlib, shutil
src = 'docs/eval_manifest.json'
dst = r'$snap\eval_manifest_baseline.json'
h = hashlib.sha256(open(src,'rb').read()).hexdigest()
assert h == '28e5008635337372a352c841512e0757d465aa8ecd520680341d977b90f83d3a', f'FATAL: manifest changed: {h}'
shutil.copy2(src, dst)
h2 = hashlib.sha256(open(dst,'rb').read()).hexdigest()
assert h == h2, 'FATAL: manifest copy mismatch'
print('[OK] Manifest snapshot verified')
"

# Snapshot untracked Patch 3 test file
.\.venv\Scripts\python.exe -c "
import hashlib, shutil
src = 'backend/tests/test_classifier_intent_threshold.py'
dst = r'$snap\test_classifier_intent_threshold_baseline.py'
h = hashlib.sha256(open(src,'rb').read()).hexdigest()
assert h == '33abac07f5e7738cea94a7233a463bce08a0b8632ca212cf7d06fbc8429ca8e5', f'FATAL: test file changed: {h}'
shutil.copy2(src, dst)
print('[OK] Patch 3 test file snapshot verified')
"

Write-Host "[OK] Pre-integration snapshot complete: $snap"
```

### Step 2: Immutable Historical Archive Creation
```powershell
# [WRITE — CREATES ARCHIVE FILE]
$archivePath = "data/queries/archive/gold_scripted_candidate_legacy_leaked_8dc38285.jsonl"
$canonicalPath = "data/queries/gold_scripted_candidate.jsonl"
$expectedHistSha = "8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1"

New-Item -ItemType Directory -Path "data/queries/archive" -ErrorAction SilentlyContinue

if (Test-Path $archivePath) {
    $existingSha = (Get-FileHash $archivePath -Algorithm SHA256).Hash.ToLower()
    if ($existingSha -ne $expectedHistSha) {
        throw "FATAL: Archive exists with wrong SHA-256: $existingSha. Aborting."
    }
    Write-Host "[OK] Archive already exists with correct SHA-256."
} else {
    $canonSha = (Get-FileHash $canonicalPath -Algorithm SHA256).Hash.ToLower()
    if ($canonSha -ne $expectedHistSha) {
        throw "FATAL: Canonical baseline digest mismatch: $canonSha. Cannot archive. Aborting."
    }
    Copy-Item -Path $canonicalPath -Destination $archivePath -ErrorAction Stop
    $verifySha = (Get-FileHash $archivePath -Algorithm SHA256).Hash.ToLower()
    if ($verifySha -ne $expectedHistSha) {
        throw "FATAL: Archive post-copy digest mismatch: $verifySha. Aborting."
    }
    Write-Host "[OK] Historical archive created and verified."
}
```

### Step 3: Promote Canonical Dataset
```powershell
# [WRITE — OVERWRITES gold_scripted_candidate.jsonl]
$proposalPath = "data/proposals/leakage_resistant_split/gold_scripted_candidate_proposal.jsonl"
$canonicalPath = "data/queries/gold_scripted_candidate.jsonl"
$expectedPropSha = "60a9a6ee9a847d451e27d2daeb44fc9121c06da1f14748018fbcfd0cdaec988e"

$propSha = (Get-FileHash $proposalPath -Algorithm SHA256).Hash.ToLower()
if ($propSha -ne $expectedPropSha) {
    throw "FATAL: Proposal digest mismatch before promotion: $propSha. Aborting."
}
Copy-Item -Path $proposalPath -Destination $canonicalPath -Force
$promotedSha = (Get-FileHash $canonicalPath -Algorithm SHA256).Hash.ToLower()
if ($promotedSha -ne $expectedPropSha) {
    throw "FATAL: Promoted file digest mismatch: $promotedSha. Aborting."
}
Write-Host "[OK] Canonical file promoted to $expectedPropSha"
```

### Step 4: Apply Code Diff and Generate Strategy B Patch Artifact
```powershell
# [WRITE — PATCHES SOURCE FILES]
# 4a. Capture pre-code-patch state for Strategy B patch artifact
git diff > "$snap\pre_code_patch_state.patch"

# 4b. Apply the unified code diff from Section 3 to:
#   backend/scripts/evaluate_classifiers_rq2.py
#   backend/scripts/build_pooled_relevance.py
#   backend/scripts/export_annotation_template.py
#   backend/scripts/train_classifiers.py
#   backend/eval/tools/make_manifest.py
# (Apply manually or via a pre-prepared patch file)

# 4c. Create backend/tests/test_gold_split_integrity.py from Section 4

# 4d. Capture Strategy B code changes as reversible patch artifact
git diff backend/scripts/evaluate_classifiers_rq2.py `
         backend/scripts/build_pooled_relevance.py `
         backend/scripts/export_annotation_template.py `
         backend/scripts/train_classifiers.py `
         backend/eval/tools/make_manifest.py `
> "data/proposals/leakage_resistant_split/strategy_b_code_changes.patch"

Write-Host "[OK] strategy_b_code_changes.patch saved. Verify before rollback use."
```

### Step 5: Regenerate Evaluation Manifest
```powershell
# [WRITE — REGENERATES docs/eval_manifest.json]
.\.venv\Scripts\python.exe -m backend.eval.tools.make_manifest
```

### Step 6: Post-Integration Validation
```powershell
# [READ-ONLY POST-PROMOTION VALIDATION]
.\.venv\Scripts\python.exe -m pytest backend/tests/test_gold_split_integrity.py -v
.\.venv\Scripts\python.exe -m pytest -q --tb=short
.\.venv\Scripts\python.exe -c "
from backend.app.db.session import SessionLocal
from backend.app.db.models_v3 import Consultation, EvalRun
db = SessionLocal()
c, e = db.query(Consultation).count(), db.query(EvalRun).count()
db.close()
assert c == 2338 and e == 29, f'DB changed: {c} consultations, {e} eval_runs'
print(f'[OK] PostgreSQL unchanged: {c} consultations, {e} eval_runs')
"
```

---

## 7. Safe Rollback Protocol (Write-Capable — Do Not Execute Without Authorization)

> [!CAUTION]
> **NEVER** run `git checkout .`, `git reset --hard`, or `git clean`. These destroy Patches 1–3.

```powershell
# [WRITE — ROLLBACK — EXECUTE ONLY IF REVERSAL IS AUTHORIZED]

# PRECONDITION 1: strategy_b_code_changes.patch must exist and pass dry-run
if (-not (Test-Path "data/proposals/leakage_resistant_split/strategy_b_code_changes.patch")) {
    throw "FATAL: strategy_b_code_changes.patch not found. Cannot reverse Strategy B."
}
git apply -R --check "data/proposals/leakage_resistant_split/strategy_b_code_changes.patch"
if ($LASTEXITCODE -ne 0) { throw "FATAL: Strategy B patch does not apply cleanly in reverse. Aborting." }

# PRECONDITION 2: External snapshot must exist and manifest baseline must verify
$snap = "$env:USERPROFILE\CarePilotAI-snapshots\pre_integration_<timestamp>"  # set actual timestamp
if (-not (Test-Path "$snap\eval_manifest_baseline.json")) {
    throw "FATAL: Baseline manifest snapshot not found at $snap. Aborting."
}
.\.venv\Scripts\python.exe -c "
import hashlib
h = hashlib.sha256(open(r'$snap\eval_manifest_baseline.json','rb').read()).hexdigest()
assert h == '28e5008635337372a352c841512e0757d465aa8ecd520680341d977b90f83d3a', f'FATAL: snapshot manifest corrupted: {h}'
print('[OK] Snapshot manifest verified')
"

# PRECONDITION 3: Historical archive must exist and match before restoring canonical
$archivePath = "data/queries/archive/gold_scripted_candidate_legacy_leaked_8dc38285.jsonl"
$expectedHistSha = "8dc3828539bb552795e76b5f8afb3a8141d782d11ccd13f6d870a1f3c09d3fa1"
$archSha = (Get-FileHash $archivePath -Algorithm SHA256).Hash.ToLower()
if ($archSha -ne $expectedHistSha) {
    throw "FATAL: Historical archive digest mismatch: $archSha. Aborting rollback."
}

# Step R1: Reverse Strategy B code changes (does NOT touch train_classifiers Patch 2 lines)
git apply -R "data/proposals/leakage_resistant_split/strategy_b_code_changes.patch"

# Step R2: Remove Strategy B test file
Remove-Item "backend/tests/test_gold_split_integrity.py" -Force -ErrorAction SilentlyContinue

# Step R3: Restore canonical dataset from archive (archive is preserved)
Copy-Item -Path $archivePath -Destination "data/queries/gold_scripted_candidate.jsonl" -Force
$restoredSha = (Get-FileHash "data/queries/gold_scripted_candidate.jsonl" -Algorithm SHA256).Hash.ToLower()
if ($restoredSha -ne $expectedHistSha) {
    throw "FATAL: Restored canonical digest mismatch: $restoredSha. Aborting."
}

# Step R4: Restore eval manifest from external snapshot
Copy-Item -Path "$snap\eval_manifest_baseline.json" -Destination "docs/eval_manifest.json" -Force
$manifestSha = (Get-FileHash "docs/eval_manifest.json" -Algorithm SHA256).Hash.ToLower()
if ($manifestSha -ne "28e5008635337372a352c841512e0757d465aa8ecd520680341d977b90f83d3a") {
    throw "FATAL: Restored manifest digest mismatch. Aborting."
}

# Step R5: Verify git diff fingerprint matches pre-integration baseline exactly
.\.venv\Scripts\python.exe -c "
import subprocess, hashlib
d = subprocess.check_output(['git','diff'])
h = hashlib.sha256(d).hexdigest()
if h != '624b337d10deeb4c0e5adbfb4486655c42d08d97a4e0284169284371124d58fb':
    raise AssertionError(f'FATAL: git diff fingerprint mismatch after rollback: {h}')
cached = subprocess.check_output(['git','diff','--cached'])
if cached.strip():
    raise AssertionError(f'FATAL: staged changes present after rollback: {len(cached)} bytes')
print('[OK] Working tree restored to exact pre-integration baseline')
"

# Step R6: Verify regression suite returns to 222 tests
.\.venv\Scripts\python.exe -m pytest -q --tb=short
Write-Host "[OK] Rollback complete."
```

---

## 8. Remaining Assumptions and Unverified Claims

| # | Claim | Status |
|---|---|---|
| 1 | `tau_high = 0.25` and `tau_soon = 0.30` were optimally selected | **Unverified** — hardcoded literals; original selection procedure not in-repo |
| 2 | `train_classifiers.py` Section 4b does not leak test labels into threshold tuning | **Verified**: `tau_high` and `tau_soon` are hardcoded at lines 117-118, not computed from gold data |
| 3 | `GOLD_PATH` always resolves to `gold_scripted_candidate.jsonl` | **Verified**: `gold.jsonl` does not exist; fallback is confirmed |
| 4 | Strategy B promotion changes Section 4b training input | **Unverified risk**: `GOLD_PATH` will point to the promoted (leakage-resistant) file post-promotion; training using `split_filter="dev"` restricts this to 149 dev records, but impact on model metrics is empirically unmeasured |
| 5 | Post-promotion regression suite grows to 228+ tests | **Unverified**: depends on import availability and all tests passing |
| 6 | `strategy_b_code_changes.patch` is a clean reversible patch | **Cannot be pre-verified** — the patch does not exist yet; precondition check added to rollback |
| 7 | `compute_safety_metrics` consumers outside `evaluate_classifiers_rq2.py` exist | **Not audited** — only `evaluate_classifiers_rq2.py` has been inspected; other scripts may import it |
