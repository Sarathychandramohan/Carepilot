-- =====================================================================
-- CarePilot AI — rollback_appointments_v1.sql
-- Rollback for migrate_appointments_v1.sql
--
-- STATUS: PREPARED ONLY. Execute only on the separately approved migration
-- (or on a disposable dry-run database during the dry-run procedure).
--
-- DATA-LOSS STATEMENT (explicit, as required):
--   DROP TABLE appointments permanently removes every appointment
--   recommendation row and all patient response history recorded there.
--   In this prototype no other record stores that information; anything
--   created since the migration was applied is unrecoverable once this
--   script runs (the pg_dump taken before the forward migration remains
--   the only recovery path, if one exists).
--
-- Fail-closed behavior: the script REFUSES to drop a non-empty table.
-- Only after the responsible operator has explicitly decided that the
-- rows are disposable should the guarded RAISE be bypassed (see the
-- marked line below).
-- =====================================================================

BEGIN;

DO $$
DECLARE
    table_exists boolean;
    row_count bigint;
BEGIN
    SELECT EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name = 'appointments'
          AND table_type = 'BASE TABLE'
    ) INTO table_exists;

    IF NOT table_exists THEN
        RAISE NOTICE 'Table "appointments" does not exist; nothing to roll back.';
        RETURN;
    END IF;

    SELECT count(*) INTO row_count FROM appointments;
    IF row_count > 0 THEN
        RAISE EXCEPTION
            'REFUSING TO DROP: "appointments" contains % row(s). Dropping is CANNOT-BE-UNDONE and destroys all recorded recommendations and patient responses. Only proceed after explicitly accepting the data-loss statement above.', row_count;
    END IF;

    DROP TABLE appointments;
    RAISE NOTICE 'Table "appointments" dropped (empty; no data was lost).';
END
$$;

COMMIT;
