"""
D:\\CarePilotAI\\backend\\scripts\\create_concurrency_test_db.py

Provisioning helper for the Phase 3 disposable PostgreSQL integration database
used by backend/tests/test_lifecycle_concurrency.py.

Safety model (Phase 3 authorization, condition 2/3):
- Credentials are ONLY taken from explicitly supplied environment variables.
- The application backend/.env file is NEVER read and its URLs are never
  transformed or reused for provisioning.
- The console and evidence files only ever print masked URLs (no passwords).
- The created database name must match the allowed disposable identity
  pattern exactly; anything else is refused before any connection is made.

Usage:
    # 1) Supply explicit URLs (maintenance URL, e.g. .../postgres, and the
    #    desired disposable test URL base). Example shell usage:
    #   $env:CAREPILOT_ADMIN_DB_URL = "postgresql://postgres:<pw>@localhost:5432/postgres"
    #   python -m backend.scripts.create_concurrency_test_db --create
    #
    # 2) The command prints the exact database name and a masked URL; add the
    #    dbname to your test URL when running the concurrency suite.

    # 3) Cleanup: the script may drop ONLY a database that matches the allowed
    #    identity pattern AND is positively recorded, by this run marker, as
    #    having been created by the helper.
    #   python -m backend.scripts.create_concurrency_test_db --drop --name carepilot_conc_YYYYMMDD_HHMMSS

This script never touches carepilot_v3, never initializes ChromaDB, and never
modifies application code or schemas beyond creating/dropping its own
disposable database.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ALLOWED_DBNAME_PATTERN = re.compile(r"^carepilot_conc_[0-9]{8}_[0-9]{6}$")
FORBIDDEN_TOKEN = "carepilot_v3"

# Ledger of databases positively created by this helper (no credentials stored).
LEDGER_FILE = Path(os.environ.get(
    "CAREPILOT_CONC_RUNS_LEDGER",
    str(Path(tempfile.gettempdir()) / "carepilot_conc_runs.json"),
))


def _normalize_psycopg3(raw_url: str, *, require_dbname: bool = True):
    """Accept postgresql:// or postgresql+psycopg://; force the psycopg3 dialect."""
    url = make_url(raw_url.strip())
    if url.drivername in ("postgresql",):
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        raise SystemExit(
            "ERROR: test/admin URLs must use the psycopg3 dialect "
            f"(postgresql+psycopg://...). Got drivername '{url.drivername}'."
        )
    if require_dbname and not url.database:
        raise SystemExit("ERROR: URL must include a database name.")
    return url


def _masked(url) -> str:
    return url.render_as_string(hide_password=True)


def _assert_allowed_identity(dbname: str) -> None:
    if FORBIDDEN_TOKEN in dbname:
        raise SystemExit(
            f"SAFETY STOP: database name '{dbname}' contains '{FORBIDDEN_TOKEN}'. "
            "Only disposable concurrent-test databases are permitted."
        )
    if not ALLOWED_DBNAME_PATTERN.match(dbname):
        raise SystemExit(
            f"SAFETY STOP: database name '{dbname}' does not match the allowed "
            f"disposable identity pattern '{ALLOWED_DBNAME_PATTERN.pattern}'."
        )


def _load_ledger() -> dict:
    if LEDGER_FILE.exists():
        return json.loads(LEDGER_FILE.read_text(encoding="utf-8"))
    return {"created": []}


def _save_ledger(ledger: dict) -> None:
    LEDGER_FILE.write_text(
        json.dumps(ledger, indent=2), encoding="utf-8"
    )
    print(f"Ledger updated: {_masked_ledger_path()}")


def _masked_ledger_path() -> str:
    return str(LEDGER_FILE)


def _maintenance_engine(args, url):
    """Admin/engine for the dedicated maintenance database (DDL runs AUTOCOMMIT)."""
    return create_engine(
        url,
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 5},
        pool_pre_ping=True,
    )


def cmd_create(args) -> int:
    admin_raw = os.environ.get("CAREPILOT_ADMIN_DB_URL", "")
    if not admin_raw:
        print(
            "ERROR: set CAREPILOT_ADMIN_DB_URL to a maintenance connection, e.g.\n"
            "  postgresql://postgres:<pw>@localhost:5432/postgres\n"
            "(never backend/.env; never printed)."
        )
        return 2
    admin_url = _normalize_psycopg3(admin_raw)
    run_stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    new_dbname = f"carepilot_conc_{run_stamp}"
    _assert_allowed_identity(new_dbname)

    engine = _maintenance_engine(args, admin_url)
    try:
        with engine.connect() as conn:
            # Verify we are connected to the maintenance database, not a data DB.
            current = conn.execute(text("SELECT current_database()")).scalar_one()
            if current == "carepilot_v3":
                print("SAFETY STOP: maintenance URL points at carepilot_v3.")
                return 2
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :n"),
                {"n": new_dbname},
            ).scalar()
            if exists:
                # Not unique enough after a same-second re-run; regenerate once.
                new_dbname = f"carepilot_conc_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
                _assert_allowed_identity(new_dbname)
                exists = conn.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = :n"),
                    {"n": new_dbname},
                ).scalar()
                if exists:
                    print("SAFETY STOP: duplicate run database name; refusing to reuse.")
                    return 2

            conn.execute(text(f'CREATE DATABASE "{new_dbname}"'))
    finally:
        engine.dispose()

    test_url = os.environ.get("CAREPILOT_TEST_DB_URL", "")
    if test_url:
        user_url = _normalize_psycopg3(test_url, require_dbname=False)
        final_db_url = user_url.set(database=new_dbname)
    else:
        # Derive the URL from the admin URL minus its database name.
        final_db_url = admin_url.set(database=new_dbname)

    ledger = _load_ledger()
    ledger["created"].append({
        "name": new_dbname,
        "created_at": dt.datetime.now().isoformat(),
        "host": final_db_url.host,
        "port": final_db_url.port,
    })
    _save_ledger(ledger)

    print("Created disposable concurrency-test database:")
    print(f"  database name : {new_dbname}")
    print(f"  masked test URL: {_masked(final_db_url)}")
    print("Set CAREPILOT_TEST_DB_URL to include this database name before running the suite.")
    return 0


def cmd_drop(args) -> int:
    name = (args.name or "").strip()
    _assert_allowed_identity(name)  # refuse anything not matching the pattern
    ledger = _load_ledger()
    recorded = [entry for entry in ledger["created"] if entry.get("name") == name]
    if not recorded and not args.force_ledger_ok:
        print(
            f"SAFETY STOP: database '{name}' is not recorded in the run ledger as a "
            "database created by this helper; refusing destructive cleanup."
        )
        print(f"Ledger path: {_masked_ledger_path()}")
        return 2
    admin_raw = os.environ.get("CAREPILOT_ADMIN_DB_URL", "")
    if not admin_raw:
        print("ERROR: set CAREPILOT_ADMIN_DB_URL before dropping.")
        return 2
    admin_url = _normalize_psycopg3(admin_raw)
    engine = create_engine(
        admin_url,
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 5},
        pool_pre_ping=True,
    )
    try:
        with engine.connect() as conn:
            current = conn.execute(text("SELECT current_database()")).scalar_one()
            if current == name:
                print("SAFETY STOP: refusing to drop the maintenance database itself.")
                return 2
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}
            ).scalar()
            if not exists:
                print(f"Database '{name}' does not exist; nothing to drop.")
                ledger["created"] = [e for e in ledger["created"] if e.get("name") != name]
                _save_ledger(ledger)
                return 0
            conn.execute(
                text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                     "WHERE datname = :n AND pid <> pg_backend_pid()"),
                {"n": name},
            )
            conn.execute(text(f'DROP DATABASE "{name}"'))
        ledger["created"] = [e for e in ledger["created"] if e.get("name") != name]
        _save_ledger(ledger)
        print(f"Dropped disposable database '{name}'.")
        return 0
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Disposable CarePilot concurrency-test DB helper")
    parser.add_argument("--create", action="store_true", help="Create a uniquely named disposable test database.")
    parser.add_argument("--drop", action="store_true", help="Drop a previously created disposable database by exact name.")
    parser.add_argument("--name", default=None, help="Database name for --drop (must match the allowed pattern and be ledger-recorded).")
    args = parser.parse_args()
    if args.create:
        return cmd_create(args)
    if args.drop:
        return cmd_drop(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
