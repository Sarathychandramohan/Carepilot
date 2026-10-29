# CarePilot appointment persistence proposal — FINAL v1 (approved design)

**Status:** Approved design (Phase 5 review + user authorization adopting decisions D1–D7). The SQLAlchemy model (`backend/app/db/models_v3.py::Appointment`), the four routes (`backend/app/api/appointments.py`), the isolated test suite and THIS migration **preparation** exist. **No migration has been applied to any application database** — applying it to `carepilot_v3` still requires the separate approval gate in §7.

## 1. Scope

One PostgreSQL table supports the current prototype workflow: a clinician recommends one follow-up for a consultation, and the linked patient confirms or declines it inside CarePilot's portal. It does not represent clinician availability, calendar integration, automatic booking, reminders, or emergency handling. A `patient_confirmed` row records an intention in the portal and is **not** an externally scheduled appointment — no external scheduling system exists in this deployment.

## 2. Approved decisions (D1–D7)

| # | Decision | Adopted |
|---|---|---|
| **D1** | Time representation | `proposed_start_at` is `TIMESTAMPTZ` (absolute instant; the API accepts naive input as UTC and returns ISO-8601 with offset). Audit timestamps (`recommended_at`, `patient_responded_at`, `created_at`, `updated_at`) keep the project's naive-UTC convention. |
| **D2** | Duplicate prevention | Hard named `UNIQUE(consultation_id)` — one recommendation per consultation; no re-recommendation after decline/cancel in v1. |
| **D3** | Cancellation | Only the clinician who created the recommendation (`doctor_user_id`) may cancel. |
| **D4** | Completion | `completed` is omitted in v1; nothing produces it. Four-state lifecycle. |
| **D5** | Patient-initiated requests | Out of scope; the existing truthful HTTP 503 stubs under `/api/appointments/requests` remain unchanged. |
| **D6** | Prerequisites | Migration verifies `users`, `patients`, `consultations` exist and `consultations` is referentially consistent, else aborts (fail-closed). |
| **D7** | Timing | Recommendations require `thread_status ∈ {approved, delivered}` AND `doctor_action ∈ {approved, edited}` AND NOT (`is_red_flag_override` OR `urgency_final = 'urgent'`). |

Approved deviation from the Phase 5 draft SQL: server defaults are `(now() AT TIME ZONE 'UTC')` rather than plain `CURRENT_TIMESTAMP`, so a non-UTC session TimeZone can never write local-time values into the naive-UTC audit columns. Every model column and constraint name below mirrors the migration SQL exactly.

## 3. Table (final v1)

| Column | Type | Null | Purpose |
|---|---|---:|---|
| `id` | `VARCHAR(36)` PK | no | Application-generated UUID string |
| `patient_id` | `VARCHAR(36)` FK `patients.id` | no | Authorized patient (always derived server-side from the consultation row) |
| `doctor_user_id` | `INTEGER` FK `users.id` | no | Clinician who made the recommendation (server-verified principal) |
| `consultation_id` | `VARCHAR(36)` FK `consultations.id` | no | Reviewed consultation that justified the follow-up; `UNIQUE` |
| `proposed_start_at` | `TIMESTAMPTZ` | yes | Specific proposed instant, if the clinician provides one |
| `follow_up_window` | `VARCHAR(100)` | yes | Clinician text such as "within 2 weeks"; never displayed to patients as a date/time |
| `status` | `VARCHAR(30)` | no | `recommended` (default) \| `patient_confirmed` \| `patient_declined` \| `cancelled` |
| `recommendation_note` | `TEXT` | yes | Clinician-entered reason shown to the patient |
| `patient_response_note` | `TEXT` | yes | Optional patient response note; not an availability claim |
| `recommended_at` | `TIMESTAMP` (naive-UTC) | no | Recommendation timestamp |
| `patient_responded_at` | `TIMESTAMP` (naive-UTC) | yes | Confirmation/decline timestamp |
| `created_at` / `updated_at` | `TIMESTAMP` (naive-UTC) | no | Audit columns; app-side `onupdate` for `updated_at` |

CHECK constraints: `ck_appointments_status` (four-state), `ck_appointments_time_or_window` (proposed time OR non-empty window), `ck_appointments_patient_response_time` (`patient_responded_at` required exactly when status ∈ {`patient_confirmed`, `patient_declined`} — a cancel-after-confirm keeps its earlier timestamp).

Indexes: `idx_appointments_patient_status (patient_id, status, updated_at DESC)` and `idx_appointments_doctor_status (doctor_user_id, status, updated_at DESC)`. No extra index on `consultation_id` — the UNIQUE constraint covers it.

## 4. API contract (implemented; `backend/app/api/appointments.py`)

1. `POST /api/consult/{consultation_id}/appointment-recommendation` (clinician) — locks the consultation `FOR UPDATE` first, applies the D7 guards (409 on red-flag/urgent/unapproved/unreviewed), rejects a pre-existing row (409), inserts in status `recommended`, single `commit()`. A concurrent duplicate create rolls back and maps the `IntegrityError` to `409`. Returns `201` with the persisted row.
2. `GET /api/appointments` (any authenticated caller) — patients receive only rows linked to `principal.patient_id`; clinicians only rows they themselves recommended; unauthenticated 401; no cross-patient exposure.
3. `POST /api/appointments/{id}/response` (owning patient) — `confirm`/`decline` from `recommended`; identical repeat is idempotent (200); conflicting response or any other state is 409.
4. `POST /api/appointments/{id}/cancel` (recommending clinician, D3) — from `recommended` or `patient_confirmed`; owner repeat cancel idempotent (200); cancel of `patient_declined` is 409; any other clinician is 403.

Guard failures roll back before raising (incl. `FOR UPDATE` locks); each endpoint commits at most once. Emergency/red-flag consultations (boundary D7) never enter routine scheduling.

## 5. Migration scripts (prepared only)

* `backend/scripts/migrate_appointments_v1.sql` — transactional; DO-block preconditions (D6); exact DDL with named constraints; the two indexes.
* `backend/scripts/rollback_appointments_v1.sql` — transactional `DROP TABLE appointments;` guarded by a DO-block that **refuses to drop a non-empty table**, with the explicit data-loss statement (all recommendations + patient responses are destroyed; the pre-migration `pg_dump` is the only recovery path).

Never run `Base.metadata.create_all()` against any existing application database as a shortcut.

## 6. Disposable dry-run procedure (before any `carepilot_v3` change)

1. Export, via User-scope environment variables (already configured), `CAREPILOT_ADMIN_DB_URL` (maintenance URL pointing at `postgres`) and dbname-free `CAREPILOT_TEST_DB_URL`. Never print credentials.
2. Provision a run-unique disposable database with `python -m backend.scripts.create_concurrency_test_db --create` (name pattern `carepilot_conc_YYYYMMDD_HHMMSS`; run ledger in the system temp dir; `carepilot_v3` never touched).
3. In the disposable DB, create minimal users/patients/consultations rows, then run `migrate_appointments_v1.sql` and verify §6.1. Exercise `rollback_appointments_v1.sql` once (guard refuses on a seeded row; succeeds when empty). Drop the disposable database with `--drop --name <that run's db>` only.
4. Run the isolated suite `backend/tests/test_appointments_isolated.py` on the same disposable database.

**6.1 Verification checklist (expected result after the dry run):** `information_schema` shows `appointments` as a base table; `pg_constraint` shows the named UNIQUE + 3 CHECK constraints; `pg_indexes` shows `appointments_pkey`, the two named `idx_appointments_*` indexes, and the implicit unique index `uq_appointments_consultation_id` that PostgreSQL creates for the named UNIQUE constraint (no extra `consultation_id` index exists); table row count 0; all four D1–D7 behaviors verified by the isolated suite.

## 7. Approval gate (STOP boundary)

Applying this migration to `carepilot_v3` — production-like data: never connected to in this phase — requires an explicit, separate authorization **after** the disposable dry run is green. Sequence then: (1) take a `pg_dump` of `carepilot_v3`; (2) run `migrate_appointments_v1.sql` against `carepilot_v3`; (3) verify §6.1 there; keep the dump and the rollback script for recovery. No approval, no migration.
