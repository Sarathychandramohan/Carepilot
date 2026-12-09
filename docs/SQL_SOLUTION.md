# SQL Solution Overview — CarePilot AI

**Repository:** [https://github.com/Sarathychandramohan/Carepilot](https://github.com/Sarathychandramohan/Carepilot)  
**Role of SQL in Project:** PostgreSQL relational modeling, read-only clinical EHR retrieval for grounded RAG, fail-closed DDL migrations, composite B-tree indexing, operational analytics aggregations, and high-throughput `COPY` ETL.

---

## 1. Problem & Architecture

CarePilot AI is a clinician-in-the-loop clinical communication platform. A core engineering constraint is **clinical data integrity**: patient electronic health record (EHR) facts must be retrieved quickly and accurately for AI draft grounding without any risk of live application traffic mutating historical clinical records.

To solve this, the PostgreSQL layer enforces a **dual-database isolation boundary** ([`backend/app/db/session.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/db/session.py)):

| Database | Purpose | Access Mode |
|---|---|---|
| **EHR & KB Corpus DB (`carepilot_v3`)** | Patients, encounters, lab results, conditions, prescriptions, allergies, procedures, care plans, immunizations, LOINC reference ranges, KB provenance, eval runs | **Strictly Read-Only** (`-c default_transaction_read_only=on`) |
| **Operational Consultations DB (`carepilot_consultations`)** | Portal users, multi-turn consultations, AI drafts, clinician reviews/edits, appointments, uploaded documents | **Read / Write** |

---

## 2. Key SQL Solutions Implemented

### A. Fail-Closed PostgreSQL Migrations & Data Integrity Constraints
- **File:** [`backend/scripts/migrate_appointments_v1.sql`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/migrate_appointments_v1.sql)  
- **Rollback:** [`backend/scripts/rollback_appointments_v1.sql`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/rollback_appointments_v1.sql)

Instead of blind `CREATE TABLE` statements, the migration executes an atomic `BEGIN ... COMMIT` transaction with a `DO $$ ... $$` precondition block that inspects `information_schema.tables` and runs orphan-reference checks before altering the schema:

```sql
-- Precondition check: fail closed if consultations reference missing patients
SELECT count(*) INTO orphaned_patients
FROM consultations c
LEFT JOIN patients p ON p.id = c.patient_id
WHERE p.id IS NULL;

IF orphaned_patients > 0 THEN
    RAISE EXCEPTION 'PRECONDITION FAILED: % consultation row(s) reference a missing patients.id; migration aborted', orphaned_patients;
END IF;
```

The DDL enforces business rules directly in PostgreSQL using named `UNIQUE` and `CHECK` constraints, timezone-aware instants (`TIMESTAMPTZ`), and UTC-safe server defaults (`(now() AT TIME ZONE 'UTC')`):

```sql
CONSTRAINT uq_appointments_consultation_id UNIQUE (consultation_id),
CONSTRAINT ck_appointments_status CHECK (
    status IN ('recommended', 'patient_confirmed', 'patient_declined', 'cancelled')
),
CONSTRAINT ck_appointments_time_or_window CHECK (
    proposed_start_at IS NOT NULL
    OR NULLIF(BTRIM(follow_up_window), '') IS NOT NULL
),
CONSTRAINT ck_appointments_patient_response_time CHECK (
    (status IN ('patient_confirmed', 'patient_declined') AND patient_responded_at IS NOT NULL)
    OR (status NOT IN ('patient_confirmed', 'patient_declined'))
)
```

The paired rollback script (`rollback_appointments_v1.sql`) similarly fails closed if `appointments` contains rows, preventing accidental data loss.

---

### B. Grounded Clinical EHR Retrieval (`JOIN`, `COALESCE`, `ANY`, `NULLS LAST`)
- **File:** [`backend/app/pipeline/retrieve_ehr.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/retrieve_ehr.py)
- **Context Helper:** [`backend/app/pipeline/orchestrator.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/orchestrator.py) (`_get_patient_context`)

During Stage B3.1 of the RAG pipeline, SQL queries filter patient-specific clinical facts by intent and normalized LOINC codes, enrich missing lab bounds via `LEFT JOIN reference_ranges`, and return citation-keyed (`stable_eid`) records:

```sql
SELECT
    lr.id, lr.stable_eid, lr.code, lr.description,
    lr.numeric_value, lr.value, lr.units,
    lr.observed_at, lr.is_abnormal, lr.is_outlier,
    COALESCE(lr.ref_min, rr.ref_min) AS ref_min,
    COALESCE(lr.ref_max, rr.ref_max) AS ref_max
FROM lab_results lr
LEFT JOIN reference_ranges rr
    ON rr.code = lr.code
WHERE lr.patient_id = :pid
  AND lr.code = ANY(:codes)
ORDER BY lr.observed_at DESC
LIMIT :k
```

For prompt context assembly, `_get_patient_context` uses correlated subqueries with `STRING_AGG` and `stop_date IS NULL` filtering to fetch the 5 most recent active conditions and medications in a single round-trip:

```sql
SELECT first_name, last_name, birth_date,
       (SELECT STRING_AGG(description, ', ') FROM (
            SELECT description FROM conditions
            WHERE patient_id = p.id AND stop_date IS NULL
            ORDER BY start_date DESC NULLS LAST LIMIT 5
       ) recent_conditions) AS conditions,
       (SELECT STRING_AGG(description, ', ') FROM (
            SELECT description FROM prescriptions
            WHERE patient_id = p.id AND stop_date IS NULL
            ORDER BY start_date DESC NULLS LAST LIMIT 5
       ) recent_prescriptions) AS medications
FROM patients p WHERE p.id = :pid
```

---

### C. Composite Indexing, Backfills & Latency Verification
- **Index & Backfill Script:** [`backend/scripts/fix_stable_eids_and_indexes.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/fix_stable_eids_and_indexes.py)
- **Schema Models:** [`backend/app/db/models_v3.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/db/models_v3.py)
- **JSON → JSONB Migration:** [`backend/scripts/convert_json_to_jsonb.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/convert_json_to_jsonb.py)
- **Latency Benchmark:** [`backend/scripts/verify_ehr_latency.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/verify_ehr_latency.py) | [`data/manifests/ehr_latency_report.json`](https://github.com/Sarathychandramohan/Carepilot/blob/main/data/manifests/ehr_latency_report.json)

To support low-latency two-stage EHR lookups across the 2,000-patient Synthea corpus, composite B-tree indexes match the exact `WHERE` + `ORDER BY` access patterns:

```sql
CREATE INDEX IF NOT EXISTS idx_lab_patient_code_date ON lab_results (patient_id, code, observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_cond_patient_stopdate ON conditions (patient_id, stop_date);
CREATE INDEX IF NOT EXISTS idx_rx_patient_stopdate ON prescriptions (patient_id, stop_date);
CREATE INDEX IF NOT EXISTS idx_enc_patient_start ON encounters (patient_id, start_time DESC);
CREATE INDEX IF NOT EXISTS idx_pat_alive ON patients (is_alive, is_demo_fixture);
```

**Measured Benchmark Results** (20 sampled patients against `p95 <= 200 ms` target in `ehr_latency_report.json`):
- `active_conditions`: **p50 = 0.59 ms**, **p95 = 0.83 ms**, max = 1.07 ms (`PASS`)
- `creatinine_labs_recent5`: **p50 = 0.46 ms**, **p95 = 0.70 ms**, max = 0.90 ms (`PASS`)
- `active_medications`: **p50 = 0.64 ms**, **p95 = 0.90 ms**, max = 0.96 ms (`PASS`)

---

### D. Single-Pass Operational Analytics (`FILTER (WHERE ...)`)
- **File:** [`backend/app/api/analytics.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/api/analytics.py)

The `/api/analytics/summary` endpoint aggregates consultation throughput, clinician override/edit rates, faithfulness scores, and generation latency in one SQL scan using PostgreSQL conditional `FILTER` clauses (excluding evaluation runs via `WHERE is_eval = FALSE`):

```sql
SELECT
    COUNT(*)                                                              AS total_consultations,
    COUNT(*) FILTER (WHERE thread_status = 'awaiting_doctor')             AS awaiting_doctor,
    COUNT(*) FILTER (WHERE thread_status = 'approved')                    AS approved,
    COUNT(*) FILTER (WHERE thread_status = 'delivered')                   AS delivered,
    COUNT(*) FILTER (WHERE thread_status = 'rejected')                    AS rejected,
    COUNT(*) FILTER (WHERE doctor_action = 'approved')                    AS approved_no_edit,
    COUNT(*) FILTER (WHERE doctor_action = 'edited')                      AS edited,
    COUNT(*) FILTER (WHERE is_red_flag_override IS TRUE)                  AS red_flag_overrides,
    COUNT(*) FILTER (WHERE validation_status = 'manual_required')         AS manual_required,
    AVG(faithfulness_score) FILTER (WHERE faithfulness_score IS NOT NULL) AS avg_faithfulness,
    AVG(citation_entailment_score) FILTER (WHERE citation_entailment_score IS NOT NULL) AS avg_entailment,
    AVG(generation_latency_ms) FILTER (WHERE generation_latency_ms IS NOT NULL)         AS avg_latency_ms,
    AVG(consultation_edit_weight) FILTER (WHERE consultation_edit_weight IS NOT NULL)   AS avg_edit_weight
FROM consultations
WHERE is_eval = FALSE
```

---

### E. High-Throughput Bulk ETL (`COPY FROM STDIN`) & Versioned Migrations
- **Bulk Loader:** [`backend/scripts/synthea_bulk_load.py`](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/synthea_bulk_load.py) — loads 8 Synthea clinical tables in foreign-key dependency order using PostgreSQL `COPY FROM STDIN` (`psycopg`) and `ON CONFLICT DO NOTHING` for idempotent re-runs.
- **Alembic Migrations:** [`backend/alembic/versions/`](https://github.com/Sarathychandramohan/Carepilot/tree/main/backend/alembic/versions) — tracks incremental schema evolution across 5 revisions (`0001`–`0005`), including partial unique indexes (`postgresql_where=sa.text("oidc_subject IS NOT NULL")`).

---

## 3. Direct GitHub File Links

- Migration & Rollback DDL: [migrate_appointments_v1.sql](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/migrate_appointments_v1.sql) | [rollback_appointments_v1.sql](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/rollback_appointments_v1.sql)
- Clinical EHR Retrieval Queries: [retrieve_ehr.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/pipeline/retrieve_ehr.py)
- Operational Analytics SQL: [analytics.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/api/analytics.py)
- Schema & Composite Indexes: [models_v3.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/app/db/models_v3.py) | [fix_stable_eids_and_indexes.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/fix_stable_eids_and_indexes.py)
- Bulk ETL & Latency Verification: [synthea_bulk_load.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/synthea_bulk_load.py) | [verify_ehr_latency.py](https://github.com/Sarathychandramohan/Carepilot/blob/main/backend/scripts/verify_ehr_latency.py)
