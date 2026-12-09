# Python Solution Overview — CarePilot AI

**Repository:** [https://github.com/Sarathychandramohan/Carepilot](https://github.com/Sarathychandramohan/Carepilot)  
**Role of Python in Project:** FastAPI REST API, safety-critical clinical RAG pipeline orchestration, negation-aware red-flag detection, hybrid sparse/dense retrieval & reranking, CrossEncoder NLI faithfulness validation, Redis background worker, and PostgreSQL ETL/benchmarking tooling.

---

## 1. Problem & Architecture

CarePilot AI automates draft clinical responses to patient messages while enforcing strict clinical safety invariants:
1. **Invariant I1:** No AI-generated text reaches a patient without clinician approval.
2. **Invariant I3:** Any active emergency/red-flag hit immediately bypasses draft generation and routes the case to the urgent clinician queue.
3. **Traceable Grounding:** Every sentence in an AI draft is validated against cited EHR records (`ehr:...`) and medical knowledge-base chunks (`kb:...`) using a local NLI CrossEncoder.

The Python backend decouples synchronous HTTP serving (**FastAPI**) from asynchronous AI inference (**Redis `BRPOP` worker**), backed by **SQLAlchemy 2.0** and **psycopg**.

---

## 2. Key Python Solutions Implemented

### A. Clinical Safety & Pipeline Orchestration
- **Orchestrator:** [`backend/app/pipeline/orchestrator.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/orchestrator.py)
- **Red-Flag Engine:** [`backend/app/pipeline/redflag.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/redflag.py)
- **Intent & Urgency Classifiers:** [`backend/app/pipeline/classify.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/classify.py)

The orchestrator runs a deterministic multi-stage pipeline (`B1 receipt -> B2 classify -> B3 retrieve -> B4 generate -> B5 validate -> B6 queue`) with support for reproducible ablation arms (`full`, `no_ehr`, `no_classifier`, `unified_context`):
- **Negation-aware emergency routing (`evaluate_red_flags`)**: Distinguishes active **FIRM HIT** symptoms (e.g., acute chest pain, FAST stroke signs, respiratory distress) from **SOFT HIT** (historical/hypothetical) and **NEGATED** mentions (`"I do not have chest pain"`), forcing `urgency_final = "urgent"` and `validation_status = "manual_required"` before any LLM call occurs.
- **Calibrated routing (`classify_intent`, `classify_urgency`)**: Loads verified local classifier snapshots (`BAAI/bge-small-en-v1.5` embeddings + serialized classifiers) and routes low-confidence queries (`max P(intent) < tau_intent` at `0.45`) to `manual_required` rather than guessing.

---

### B. Hybrid Sparse + Dense Retrieval & CrossEncoder Reranking
- **KB Retrieval:** [`backend/app/pipeline/retrieve_kb.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/retrieve_kb.py)
- **EHR Retrieval:** [`backend/app/pipeline/retrieve_ehr.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/retrieve_ehr.py)

To combine exact medical terminology matching with semantic recall:
- **Hybrid KB Retrieval (`retrieve_kb.py`)**: Combines sparse **BM25** (`bm25_index_v5.pkl`) and dense **ChromaDB** (`carepilot_kb_v5`, cosine similarity) scores via per-query min-max normalization and convex combination (`score = alpha * dense_norm + (1 - alpha) * bm25_norm`), then applies second-stage **CrossEncoder** reranking (`rerank_kb_candidates`) with sigmoid calibration and freshness weighting.
- **Boundary Normalization (`to_spec_chunk_id`)**: Uses regex translation at the retrieval boundary so every chunk conforms to `kb:{doc_id}:chunk{n:04d}` without mutating the underlying vector store.
- **Intent-Routed EHR Retrieval (`retrieve_ehr.py`)**: Maps clinical intents and `LOINC_SPECIMEN_ALIASES` (e.g., serum vs. blood creatinine/glucose/potassium) into typed `EHRChunk` dataclasses carrying `is_outlier` annotations and optional live HL7 **FHIR R4** merging.

---

### C. Sentence-Level Citation & NLI Faithfulness Gate
- **Validator:** [`backend/app/pipeline/validate.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/validate.py)

Before a generated draft enters the clinician review queue, `validate_draft()` checks every sentence against the exact retrieved `EHRChunk` and `KBChunk` context using two gates:
1. **B5a — Citation Coverage & Validity**: Verifies all cited IDs exist in the retrieved context lookup and flags sentences relying solely on simulation-outlier lab chunks (`has_outlier_only_sentence`).
2. **B5b — Local NLI Entailment (`cross-encoder/nli-deberta-v3-small`)**: Computes per-sentence entailment and contradiction probabilities against calibrated thresholds (`COVERAGE_THRESHOLD = 0.80`, `NLI_PASS_THRESHOLD = 0.15`, `NLI_WARN_THRESHOLD = 0.001`, `CONTRADICTION_CEILING = 0.05`, or dynamically loaded calibrated thresholds), outputting one of four deterministic statuses: `passed`, `passed_with_warning`, `passed_with_outlier_caveat`, or `manual_required`.

---

### D. Production FastAPI Service, Background Worker & Security Middleware
- **API Entrypoint:** [`backend/app/main.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/main.py)
- **Background Worker:** [`backend/app/worker.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/worker.py)
- **Database Session Layer:** [`backend/app/db/session.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/db/session.py)

- **Modular FastAPI Architecture**: Organizes clinical workflows across dedicated `APIRouter` modules (`consult`, `queue`, `patient`, `auth`, `appointments`, `analytics`, `realtime`, `documents`, `kb`, `ehr_fhir`), with lifespan secret validation, PHI-safe logging, OpenTelemetry tracing, and Prometheus `/metrics`.
- **HTTP Security & Latency Telemetry Middleware**: Records per-route request counts/latency histograms (`HTTP_REQUESTS_TOTAL`, `HTTP_REQUEST_DURATION_SECONDS`) and injects `X-Content-Type-Options`, `X-Frame-Options`, `Cache-Control: no-store` for `/api/*`, and HSTS headers.
- **Asynchronous Redis Worker (`worker.py`)**: Consumes heavy RAG + NLI jobs via Redis `BRPOP` outside the HTTP request cycle, handles `SIGINT`/`SIGTERM` gracefully, and publishes real-time queue events via Redis Pub/Sub.

---

### E. Data Engineering, Bulk ETL & Automated Verification in Python
- **Bulk Synthea ETL:** [`backend/scripts/synthea_bulk_load.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/synthea_bulk_load.py) — parses and normalizes 8 Synthea CSV tables (`clean_float`, `clean_int`, `io.StringIO` CSV buffering) and streams them via `psycopg` `cur.copy("COPY ... FROM STDIN")` in foreign-key dependency order with `--dry-run` support.
- **Query Latency Benchmarking:** [`backend/scripts/verify_ehr_latency.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/verify_ehr_latency.py) — samples live patients with `time.perf_counter()` to assert `p95 <= 200 ms` across active conditions, recent labs, and prescriptions (measured `p95 <= 0.90 ms`).

---

## 3. Direct GitHub File Links

- Pipeline Orchestration & Safety: [orchestrator.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/orchestrator.py) | [redflag.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/redflag.py) | [classify.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/classify.py)
- Hybrid Retrieval & NLI Validation: [retrieve_kb.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/retrieve_kb.py) | [retrieve_ehr.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/retrieve_ehr.py) | [validate.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/validate.py)
- FastAPI API, Analytics & Worker: [main.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/main.py) | [analytics.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/api/analytics.py) | [worker.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/worker.py)
- Python ETL & Benchmarks: [synthea_bulk_load.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/synthea_bulk_load.py) | [verify_ehr_latency.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/verify_ehr_latency.py)
