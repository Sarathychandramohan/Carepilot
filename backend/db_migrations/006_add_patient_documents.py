"""
backend/db_migrations/006_add_patient_documents.py

Migration: Create patient_documents table for authorized patient document uploads.

Usage:
    python backend/db_migrations/006_add_patient_documents.py --apply
    python backend/db_migrations/006_add_patient_documents.py --rollback
    python backend/db_migrations/006_add_patient_documents.py --check
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

sys.path.insert(0, ".")
from backend.app.db.session import engine

MIGRATION_ID = "006_add_patient_documents"

FORWARD_SQL = [
    """
    CREATE TABLE IF NOT EXISTS patient_documents (
        id                  VARCHAR(36) PRIMARY KEY,
        patient_id          VARCHAR(36) NOT NULL REFERENCES patients(id),
        uploaded_by_user_id INTEGER NOT NULL REFERENCES users(id),
        filename            VARCHAR(255) NOT NULL,
        content_type        VARCHAR(120) NOT NULL,
        category            VARCHAR(50) NOT NULL DEFAULT 'other',
        size_bytes          INTEGER NOT NULL,
        storage_path        TEXT NOT NULL,
        created_at          TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC')
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_patient_documents_patient_created
        ON patient_documents(patient_id, created_at DESC)
    """,
]

ROLLBACK_SQL = [
    "DROP INDEX IF EXISTS idx_patient_documents_patient_created",
    "DROP TABLE IF EXISTS patient_documents",
]

CHECK_SQL = """
SELECT COUNT(*) FROM information_schema.tables
WHERE table_name = 'patient_documents'
"""


def apply(conn) -> None:
    print(f"[{MIGRATION_ID}] Applying forward migration ...")
    for i, sql in enumerate(FORWARD_SQL, 1):
        print(f"  Step {i}/{len(FORWARD_SQL)} ...", end=" ", flush=True)
        conn.execute(text(sql))
        print("OK")
    conn.commit()
    print(f"[{MIGRATION_ID}] Forward migration complete.")


def rollback(conn) -> None:
    print(f"[{MIGRATION_ID}] Rolling back migration ...")
    for i, sql in enumerate(ROLLBACK_SQL, 1):
        print(f"  Step {i}/{len(ROLLBACK_SQL)} ...", end=" ", flush=True)
        conn.execute(text(sql))
        print("OK")
    conn.commit()
    print(f"[{MIGRATION_ID}] Rollback complete.")


def check(conn) -> bool:
    row = conn.execute(text(CHECK_SQL)).fetchone()
    exists = bool(row[0]) if row else False
    print(f"[{MIGRATION_ID}] patient_documents exists: {exists}")
    return exists


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=f"Migration {MIGRATION_ID}")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--apply", action="store_true")
    group.add_argument("--rollback", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()

    with engine.connect() as conn:
        if args.check:
            check(conn)
        elif args.apply:
            if check(conn):
                print("[INFO] Migration already applied.")
                sys.exit(0)
            apply(conn)
            check(conn)
        elif args.rollback:
            rollback(conn)
            check(conn)
