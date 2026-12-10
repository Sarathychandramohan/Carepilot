"""
Tests for Priority 0.3 Versioned Database Migrations (Alembic).

Verifies:
  1. Offline/unit safety guard: Alembic refuses to migrate `carepilot_v3` (read-only EHR DB).
  2. Full PostgreSQL migration round-trip on a disposable `carepilot_conc_*` database
     (when CAREPILOT_TEST_DB_URL is configured):
       empty DB -> upgrade head -> verify tables/constraints/columns
       -> downgrade 0001 -> verify incremental columns dropped
       -> downgrade base -> verify clean removal
       -> upgrade head -> verify idempotent rebuild.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_cfg() -> Config:
    return Config(str(PROJECT_ROOT / "alembic.ini"))


def test_alembic_refuses_readonly_ehr_database(monkeypatch):
    from backend.app.core.settings import settings

    ehr_url = settings.db_url
    monkeypatch.setenv("CAREPILOT_ALEMBIC_URL", ehr_url)
    cfg = _make_cfg()
    with pytest.raises(RuntimeError) as exc:
        command.current(cfg)
    assert "carepilot_v3" in str(exc.value)


def test_alembic_upgrade_downgrade_roundtrip(monkeypatch):
    raw = os.environ.get("CAREPILOT_TEST_DB_URL", "").strip()
    if not raw:
        pytest.skip("Integration test DB not configured (CAREPILOT_TEST_DB_URL unset)")

    url = make_url(raw)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    db_url_str = url.render_as_string(hide_password=False)

    monkeypatch.setenv("CAREPILOT_ALEMBIC_URL", db_url_str)
    cfg = _make_cfg()
    eng = create_engine(db_url_str)

    try:
        # Reset disposable DB cleanly so Alembic runs from empty state
        with eng.begin() as conn:
            for tbl in (
                "alembic_version",
                "patient_documents",
                "appointments",
                "consultation_replies",
                "consultations",
                "users",
                "patients",
            ):
                conn.execute(text(f"DROP TABLE IF EXISTS {tbl} CASCADE"))

        # 1. Empty DB -> head (0001 + 0002)
        command.upgrade(cfg, "head")
        insp = inspect(eng)
        tables = set(insp.get_table_names())
        assert {
            "alembic_version",
            "users",
            "consultations",
            "consultation_replies",
            "appointments",
            "patient_documents",
        }.issubset(tables)

        user_cols = {c["name"] for c in insp.get_columns("users")}
        assert "oidc_subject" in user_cols
        appt_cols = {c["name"] for c in insp.get_columns("appointments")}
        assert {"ai_suggested_start_at", "patient_suggested_start_at"}.issubset(appt_cols)
        doc_cols = {c["name"] for c in insp.get_columns("patient_documents")}
        assert {
            "storage_backend",
            "sha256_checksum",
            "scan_status",
            "scan_engine",
            "scanned_at",
            "extracted_text",
            "extraction_status",
            "extraction_engine",
            "extracted_at",
        }.issubset(doc_cols)
        assert {
            "external_booking_id",
            "external_booking_status",
            "webhook_last_event",
            "webhook_last_status",
            "webhook_last_attempt_at",
        }.issubset(appt_cols)

        checks = {c["name"] for c in insp.get_check_constraints("appointments")}
        assert {
            "ck_appointments_status",
            "ck_appointments_time_or_window",
            "ck_appointments_patient_response_time",
        }.issubset(checks)

        with eng.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            assert ver == "0006_ensure_users_id_sequence"
            col_default = conn.execute(
                text(
                    "SELECT column_default FROM information_schema.columns "
                    "WHERE table_name='users' AND column_name='id'"
                )
            ).scalar()
            assert col_default is not None and "nextval" in str(col_default)

        # 2. Downgrade 0003 -> 0001 (verifies reversible column/index drop)
        command.downgrade(cfg, "0001_consultations_baseline")
        insp = inspect(eng)
        assert "oidc_subject" not in {c["name"] for c in insp.get_columns("users")}
        assert "ai_suggested_start_at" not in {c["name"] for c in insp.get_columns("appointments")}
        assert "storage_backend" not in {c["name"] for c in insp.get_columns("patient_documents")}

        # 3. Downgrade 0001 -> base
        command.downgrade(cfg, "base")
        insp = inspect(eng)
        assert "consultations" not in set(insp.get_table_names())
        assert "appointments" not in set(insp.get_table_names())

        # 4. Upgrade base -> head cleanly
        command.upgrade(cfg, "head")
        insp = inspect(eng)
        assert {"users", "consultations", "appointments"}.issubset(set(insp.get_table_names()))
    finally:
        eng.dispose()
