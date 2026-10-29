-- =====================================================================
-- CarePilot AI — migrate_appointments_v1.sql
-- Appointment recommendation persistence (approved Phase 5 design D1–D7)
--
-- STATUS: PREPARED ONLY. DO NOT EXECUTE against any existing application
-- database (including carepilot_v3) until the separate, explicit approval
-- gate is passed. First install this into a run-unique disposable database
-- (dry run) per the procedure in docs/APPOINTMENT_SCHEMA_PROPOSAL.md.
--
-- Approved deviations from the Phase 5 draft SQL:
--   D1  proposed_start_at is TIMESTAMPTZ (absolute instant). Audit columns
--       (recommended_at/patient_responded_at/created_at/updated_at) keep the
--       project's naive-UTC convention.
--   D2  UNIQUE(consultation_id) is a NAMED constraint
--       (uq_appointments_consultation_id) — one recommendation per
--       consultation; no re-recommendation after decline/cancel in v1.
--   D3  cancels are restricted in route code (creating clinician only);
--       no schema mechanism is added for it.
--   D4  'completed' is NOT part of the status CHECK in v1.
--  -server defaults: `(now() AT TIME ZONE 'UTC')` instead of plain
--       CURRENT_TIMESTAMP, so a non-UTC session TimeZone can never write
--       local-time values into the naive-UTC audit columns.
--
-- Shortcut prohibition: never run Base.metadata.create_all() against any
-- existing application database as an alternative to this migration.
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- Preconditions (D6): fail closed if anything is missing or inconsistent.
-- ---------------------------------------------------------------------
DO $$
DECLARE
    existing_table text;
    orphaned_consultations bigint;
    orphaned_patients bigint;
BEGIN
    -- 1) Required parent tables must exist.
    SELECT t1.table_name INTO existing_table
    FROM (
        SELECT 'users'::text AS table_name
        UNION SELECT 'patients'
        UNION SELECT 'consultations'
    ) t1
    WHERE NOT EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name = t1.table_name
          AND table_type = 'BASE TABLE'
    )
    LIMIT 1;
    IF existing_table IS NOT NULL THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: required table "%" is missing; migration aborted (D6 fail-closed)', existing_table;
    END IF;

    -- 2) Target table must NOT already exist.
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name = 'appointments'
          AND table_type = 'BASE TABLE'
    ) THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: table "appointments" already exists; migration aborted';
    END IF;

    -- 3) referential consistency of existing data that the new FKs will rely on.
    SELECT count(*) INTO orphaned_patients
    FROM consultations c
    LEFT JOIN patients p ON p.id = c.patient_id
    WHERE p.id IS NULL;
    IF orphaned_patients > 0 THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: % consultation row(s) reference a missing patients.id; migration aborted', orphaned_patients;
    END IF;

    SELECT count(*) INTO orphaned_consultations
    FROM consultations c
    WHERE c.id IS NULL OR BTRIM(c.id) = '';
    IF orphaned_consultations > 0 THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: % consultation row(s) have null/empty id; migration aborted', orphaned_consultations;
    END IF;

    RAISE NOTICE 'Preconditions OK: users/patients/consultations present, appointments absent, consultations referentially consistent.';
END
$$;

-- ---------------------------------------------------------------------
-- Exact DDL
-- ---------------------------------------------------------------------
CREATE TABLE appointments (
    id VARCHAR(36) PRIMARY KEY,                              -- application-generated UUID string
    patient_id VARCHAR(36) NOT NULL REFERENCES patients(id),
    doctor_user_id INTEGER NOT NULL REFERENCES users(id),
    consultation_id VARCHAR(36) NOT NULL REFERENCES consultations(id),

    -- D1: absolute instant (timezone-aware)
    proposed_start_at TIMESTAMPTZ NULL,
    -- clinician free-text window such as "within 2 weeks"; never displayed as a date/time
    follow_up_window VARCHAR(100) NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'recommended',
    recommendation_note TEXT NULL,
    patient_response_note TEXT NULL,

    -- Audit timestamps: naive UTC (recommended_at/patient_responded_at)/naive UTC created/updated
    recommended_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC'),
    patient_responded_at TIMESTAMP NULL,
    created_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC'),
    updated_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC'),

    -- D2: exactly one recommendation per consultation
    CONSTRAINT uq_appointments_consultation_id UNIQUE (consultation_id),

    -- D4: four-state lifecycle ('completed' intentionally absent in v1)
    CONSTRAINT ck_appointments_status CHECK (
        status IN ('recommended', 'patient_confirmed', 'patient_declined', 'cancelled')
    ),

    -- At least one concrete proposal: a specific time OR a non-empty window
    CONSTRAINT ck_appointments_time_or_window CHECK (
        proposed_start_at IS NOT NULL
        OR NULLIF(BTRIM(follow_up_window), '') IS NOT NULL
    ),

    -- Response timestamp required exactly for the two patient-decided states
    -- ('recommended' and 'cancelled' allow NULL; cancelled-after-confirmed keeps its timestamp)
    CONSTRAINT ck_appointments_patient_response_time CHECK (
        (status IN ('patient_confirmed', 'patient_declined') AND patient_responded_at IS NOT NULL)
        OR (status NOT IN ('patient_confirmed', 'patient_declined'))
    )
);

-- Only the two reviewed indexes (the UNIQUE constraint covers consultation_id lookups)
CREATE INDEX idx_appointments_patient_status
    ON appointments (patient_id, status, updated_at DESC);
CREATE INDEX idx_appointments_doctor_status
    ON appointments (doctor_user_id, status, updated_at DESC);

COMMIT;
