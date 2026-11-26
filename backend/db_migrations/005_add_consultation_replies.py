"""
backend/db_migrations/005_add_consultation_replies.py

Migration: Create consultation_replies table for persistent multi-turn threads.

Usage:
    python backend/db_migrations/005_add_consultation_replies.py --apply
    python backend/db_migrations/005_add_consultation_replies.py --rollback
    python backend/db_migrations/005_add_consultation_replies.py --check
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

sys.path.insert(0, ".")
from backend.app.db.session import engine

MIGRATION_ID = "005_add_consultation_replies"

FORWARD_SQL = [
    """
    CREATE TABLE IF NOT EXISTS consultation_replies (
        id              VARCHAR(36) PRIMARY KEY,
        consultation_id VARCHAR(36) NOT NULL REFERENCES consultations(id) ON DELETE CASCADE,
        patient_id      VARCHAR(36) NOT NULL REFERENCES patients(id),
        sender_user_id  INTEGER NOT NULL REFERENCES users(id),
        sender_role     VARCHAR(20) NOT NULL CHECK (sender_role IN ('patient', 'doctor')),
        content         TEXT NOT NULL,
        created_at      TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'UTC')
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_consultation_replies_consult_created
        ON consultation_replies(consultation_id, created_at)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_consultation_replies_patient_id
        ON consultation_replies(patient_id)
    """,
]

ROLLBACK_SQL = [
    "DROP INDEX IF EXISTS idx_consultation_replies_patient_id",
    "DROP INDEX IF EXISTS idx_consultation_replies_consult_created",
    "DROP TABLE IF EXISTS consultation_replies",
]

CHECK_SQL = """
SELECT COUNT(*) FROM information_schema.tables
WHERE table_name = 'consultation_replies'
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
    print(f"[{MIGRATION_ID}] consultation_replies exists: {exists}")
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
