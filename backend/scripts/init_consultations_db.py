"""
backend/scripts/init_consultations_db.py

Creates and initializes the dedicated `carepilot_consultations` PostgreSQL
database separate from the read-only Synthea EHR dataset (`carepilot_v3`).

- Never modifies, overwrites, or deletes any EHR or historical eval rows in
  `carepilot_v3`.
- Creates `users`, `consultations`, `consultation_replies`, `appointments`,
  and `patient_documents` in `carepilot_consultations`.
- Idempotently copies portal `users` and non-eval portal consultations from
  `carepilot_v3` if `carepilot_consultations` is newly initialized.
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.core.settings import settings
from backend.app.db.session import ehr_engine, engine


DDL_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id            INTEGER PRIMARY KEY,
        username      VARCHAR(255) NOT NULL UNIQUE,
        email         VARCHAR(255) NOT NULL UNIQUE,
        full_name     VARCHAR(255),
        role          VARCHAR(50),
        created_at    TIMESTAMP DEFAULT (now() AT TIME ZONE 'UTC'),
        password_hash VARCHAR(255),
        oidc_subject  VARCHAR(255) UNIQUE,
        patient_id    VARCHAR(36),
        is_active     BOOLEAN NOT NULL DEFAULT TRUE,
        token_version INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS consultations (
        id                        VARCHAR(36) PRIMARY KEY,
        patient_id                VARCHAR(36) NOT NULL,
        query_text                TEXT NOT NULL,
        query_received_at         TIMESTAMP DEFAULT (now() AT TIME ZONE 'UTC'),
        redflag_hit_type          VARCHAR(20),
        redflag_category          VARCHAR(100),
        redflag_soft_hits         JSON,
        normalized_query          TEXT,
        normalization_trace       JSON,
        intent                    VARCHAR(50),
        intent_prob               DOUBLE PRECISION,
        intent_probs_json         JSON,
        urgency                   VARCHAR(10),
        urgency_score             DOUBLE PRECISION,
        urgency_probs_json        JSON,
        urgency_final             VARCHAR(10),
        urgency_agreement         VARCHAR(20),
        ehr_chunks_json           JSON,
        kb_chunks_json            JSON,
        retrieval_config          VARCHAR(30),
        ablation_arm              VARCHAR(30),
        retrieval_trace_json      JSON,
        patient_ehr_mismatch_flag BOOLEAN DEFAULT FALSE,
        missing_context_flag      BOOLEAN DEFAULT FALSE,
        outlier_chunk_count       INTEGER DEFAULT 0,
        ai_draft_json             JSON,
        llm_model                 VARCHAR(100),
        prompt_version            VARCHAR(20),
        generation_latency_ms     INTEGER,
        llm_urgency_self_reported VARCHAR(10),
        edit_memory_used          BOOLEAN DEFAULT FALSE,
        edit_memory_json          JSON,
        faithfulness_score        DOUBLE PRECISION,
        faithfulness_details      JSON,
        citation_validity_score   DOUBLE PRECISION,
        citation_entailment_score DOUBLE PRECISION,
        validation_status         VARCHAR(40),
        has_outlier_only_sentence BOOLEAN DEFAULT FALSE,
        thread_status             VARCHAR(30) DEFAULT 'awaiting_doctor',
        is_high_priority          BOOLEAN DEFAULT FALSE,
        is_red_flag_override      BOOLEAN DEFAULT FALSE,
        is_eval                   BOOLEAN NOT NULL DEFAULT FALSE,
        doctor_action             VARCHAR(20),
        reject_reason             VARCHAR(50),
        final_response            TEXT,
        messages_json             JSON,
        edit_distance_chars       INTEGER,
        edit_distance_words       INTEGER,
        consultation_edit_weight  DOUBLE PRECISION,
        edit_categories_json      JSON,
        doctor_review_seconds     INTEGER,
        doctor_reviewed_at        TIMESTAMP,
        edr_char                  DOUBLE PRECISION,
        edr_word                  DOUBLE PRECISION,
        patient_notified_at       TIMESTAMP,
        delivered_at              TIMESTAMP,
        approval_version          INTEGER NOT NULL DEFAULT 1,
        approved_content_hash     VARCHAR(64),
        claim_support_json        JSON,
        claim_support_score       DOUBLE PRECISION,
        created_at                TIMESTAMP DEFAULT (now() AT TIME ZONE 'UTC'),
        updated_at                TIMESTAMP DEFAULT (now() AT TIME ZONE 'UTC'),
        eval_run_id               INTEGER,
        skip_reason               VARCHAR(50),
        eval_query_id             VARCHAR(64)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_consult_patient_id ON consultations(patient_id)",
    "CREATE INDEX IF NOT EXISTS idx_consult_thread_eval ON consultations(thread_status, is_eval)",
    """
    CREATE TABLE IF NOT EXISTS consultation_replies (
        id              VARCHAR(36) PRIMARY KEY,
        consultation_id VARCHAR(36) NOT NULL REFERENCES consultations(id) ON DELETE CASCADE,
        patient_id      VARCHAR(36) NOT NULL,
        sender_user_id  INTEGER NOT NULL REFERENCES users(id),
        sender_role     VARCHAR(20) NOT NULL,
        content         TEXT NOT NULL,
        created_at      TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC'),
        CONSTRAINT ck_consultation_replies_role CHECK (sender_role IN ('patient', 'doctor'))
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_consultation_replies_consult_created ON consultation_replies(consultation_id, created_at)",
    """
    CREATE TABLE IF NOT EXISTS appointments (
        id                         VARCHAR(36) PRIMARY KEY,
        patient_id                 VARCHAR(36) NOT NULL,
        doctor_user_id             INTEGER NOT NULL REFERENCES users(id),
        consultation_id            VARCHAR(36) NOT NULL REFERENCES consultations(id),
        proposed_start_at          TIMESTAMPTZ,
        ai_suggested_start_at      TIMESTAMPTZ,
        patient_suggested_start_at TIMESTAMPTZ,
        follow_up_window           VARCHAR(100),
        status                     VARCHAR(30) NOT NULL DEFAULT 'recommended',
        recommendation_note        TEXT,
        patient_response_note      TEXT,
        recommended_at             TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC'),
        patient_responded_at       TIMESTAMP,
        created_at                 TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC'),
        updated_at                 TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC'),
        CONSTRAINT uq_appointments_consultation_id UNIQUE (consultation_id),
        CONSTRAINT ck_appointments_status CHECK (status IN ('recommended', 'patient_confirmed', 'patient_declined', 'cancelled')),
        CONSTRAINT ck_appointments_time_or_window CHECK (proposed_start_at IS NOT NULL OR NULLIF(BTRIM(follow_up_window), '') IS NOT NULL),
        CONSTRAINT ck_appointments_patient_response_time CHECK (
            (status IN ('patient_confirmed', 'patient_declined') AND patient_responded_at IS NOT NULL)
            OR (status NOT IN ('patient_confirmed', 'patient_declined'))
        )
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_appointments_patient_status ON appointments(patient_id, status, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_appointments_doctor_status ON appointments(doctor_user_id, status, updated_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS patient_documents (
        id                  VARCHAR(36) PRIMARY KEY,
        patient_id          VARCHAR(36) NOT NULL,
        uploaded_by_user_id INTEGER NOT NULL REFERENCES users(id),
        filename            VARCHAR(255) NOT NULL,
        content_type        VARCHAR(120) NOT NULL,
        category            VARCHAR(50) NOT NULL DEFAULT 'other',
        size_bytes          INTEGER NOT NULL,
        storage_path        TEXT NOT NULL,
        created_at          TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC')
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_patient_documents_patient_created ON patient_documents(patient_id, created_at DESC)",
]


def _ensure_database_exists() -> str:
    import os
    url = make_url(settings.consult_db_url)
    target_db = url.database or "carepilot_consultations"
    app_owner = url.username or "carepilot"
    admin_env = os.environ.get("CAREPILOT_TEST_DB_URL", "").strip()
    admin_candidates = []
    if admin_env:
        au = make_url(admin_env).set(drivername="postgresql", database="postgres")
        admin_candidates.append(au.render_as_string(hide_password=False))
    admin_candidates.append(
        url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    )

    last_err = None
    for admin_url in admin_candidates:
        try:
            with psycopg.connect(admin_url, autocommit=True) as conn:
                exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target_db,)).fetchone()
                if not exists:
                    conn.execute(f'CREATE DATABASE "{target_db}" OWNER "{app_owner}"')
                    print(f"[init_consultations_db] Created database '{target_db}' (owner={app_owner})")
                else:
                    print(f"[init_consultations_db] Database '{target_db}' already exists")
                return target_db
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"Could not ensure consultations database '{target_db}': {last_err}")


def _sync_initial_portal_rows() -> None:
    """Copy portal users and non-eval portal consultations from read-only EHR DB if missing."""
    with ehr_engine.connect() as ehr_conn, engine.begin() as app_conn:
        # 1. Users
        user_cols = [
            "id", "username", "email", "full_name", "role",
            "created_at", "password_hash", "patient_id", "is_active", "token_version",
        ]
        existing_uids = {r[0] for r in app_conn.execute(text("SELECT id FROM users")).fetchall()}
        ehr_users = ehr_conn.execute(text(f"SELECT {', '.join(user_cols)} FROM users ORDER BY id")).fetchall()
        copied_users = 0
        for row in ehr_users:
            if row.id in existing_uids:
                continue
            params = {col: getattr(row, col) for col in user_cols}
            app_conn.execute(
                text(f"INSERT INTO users ({', '.join(user_cols)}) VALUES ({', '.join(':' + c for c in user_cols)})"),
                params,
            )
            copied_users += 1

        # 2. Non-eval portal consultations only (never copy historical eval_runs rows)
        consult_cols = [
            "id", "patient_id", "query_text", "query_received_at", "redflag_hit_type",
            "redflag_category", "redflag_soft_hits", "normalized_query", "normalization_trace",
            "intent", "intent_prob", "intent_probs_json", "urgency", "urgency_score",
            "urgency_probs_json", "urgency_final", "urgency_agreement", "ehr_chunks_json",
            "kb_chunks_json", "retrieval_config", "ablation_arm", "retrieval_trace_json",
            "patient_ehr_mismatch_flag", "missing_context_flag", "outlier_chunk_count",
            "ai_draft_json", "llm_model", "prompt_version", "generation_latency_ms",
            "llm_urgency_self_reported", "edit_memory_used", "edit_memory_json",
            "faithfulness_score", "faithfulness_details", "citation_validity_score",
            "citation_entailment_score", "validation_status", "has_outlier_only_sentence",
            "thread_status", "is_high_priority", "is_red_flag_override", "is_eval",
            "doctor_action", "reject_reason", "final_response", "messages_json",
            "edit_distance_chars", "edit_distance_words", "consultation_edit_weight",
            "edit_categories_json", "doctor_review_seconds", "doctor_reviewed_at",
            "edr_char", "edr_word", "patient_notified_at", "delivered_at",
            "approval_version", "approved_content_hash", "claim_support_json",
            "claim_support_score", "created_at", "updated_at", "skip_reason",
        ]
        existing_cids = {r[0] for r in app_conn.execute(text("SELECT id FROM consultations")).fetchall()}
        ehr_consults = ehr_conn.execute(
            text(f"SELECT {', '.join(consult_cols)} FROM consultations WHERE is_eval = FALSE")
        ).fetchall()
        import json as _json
        json_cols = {
            "redflag_soft_hits", "normalization_trace", "intent_probs_json",
            "urgency_probs_json", "ehr_chunks_json", "kb_chunks_json",
            "retrieval_trace_json", "ai_draft_json", "edit_memory_json",
            "faithfulness_details", "messages_json", "edit_categories_json",
            "claim_support_json",
        }
        copied_consults = 0
        for row in ehr_consults:
            if row.id in existing_cids:
                continue
            params = {}
            for col in consult_cols:
                val = getattr(row, col)
                if col in json_cols and val is not None and not isinstance(val, str):
                    val = _json.dumps(val)
                params[col] = val
            placeholders = ", ".join(
                f"CAST(:{c} AS json)" if c in json_cols else f":{c}" for c in consult_cols
            )
            app_conn.execute(
                text(f"INSERT INTO consultations ({', '.join(consult_cols)}) VALUES ({placeholders})"),
                params,
            )
            copied_consults += 1

        # 3. Replies, appointments, documents belonging to copied non-eval consultations
        all_cids = {r[0] for r in app_conn.execute(text("SELECT id FROM consultations")).fetchall()}
        existing_rids = {r[0] for r in app_conn.execute(text("SELECT id FROM consultation_replies")).fetchall()}
        copied_replies = 0
        for r in ehr_conn.execute(text("SELECT id, consultation_id, patient_id, sender_user_id, sender_role, content, created_at FROM consultation_replies")).fetchall():
            if r.consultation_id in all_cids and r.id not in existing_rids:
                app_conn.execute(
                    text("INSERT INTO consultation_replies (id, consultation_id, patient_id, sender_user_id, sender_role, content, created_at) VALUES (:id, :cid, :pid, :uid, :role, :content, :created)"),
                    {"id": r.id, "cid": r.consultation_id, "pid": r.patient_id, "uid": r.sender_user_id, "role": r.sender_role, "content": r.content, "created": r.created_at},
                )
                copied_replies += 1

        print(f"[init_consultations_db] Synced users={copied_users}, portal_consultations={copied_consults}, replies={copied_replies}")


def _run_alembic_migrations() -> None:
    alembic_cfg = AlembicConfig(str(PROJECT_ROOT / "alembic.ini"))
    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())

    # Bootstrap pre-Alembic databases cleanly without losing data
    if "alembic_version" not in existing_tables and "consultations" in existing_tables:
        user_cols = {c["name"] for c in insp.get_columns("users")} if "users" in existing_tables else set()
        appt_cols = {c["name"] for c in insp.get_columns("appointments")} if "appointments" in existing_tables else set()
        if {"oidc_subject"}.issubset(user_cols) and {"ai_suggested_start_at", "patient_suggested_start_at"}.issubset(appt_cols):
            alembic_command.stamp(alembic_cfg, "0002_scheduling_and_oidc_subject")
        else:
            alembic_command.stamp(alembic_cfg, "0001_consultations_baseline")

    alembic_command.upgrade(alembic_cfg, "head")


def main() -> None:
    _ensure_database_exists()
    _run_alembic_migrations()
    _sync_initial_portal_rows()


if __name__ == "__main__":
    main()
