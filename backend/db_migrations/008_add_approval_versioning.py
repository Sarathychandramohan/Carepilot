"""
backend/db_migrations/008_add_approval_versioning.py

Migration: Add approval_version and approved_content_hash columns to consultations
so approved responses are cryptographically bound to the delivered version and
pre-delivery edits invalidate prior approvals.

Usage:
    python backend/db_migrations/008_add_approval_versioning.py --apply
    python backend/db_migrations/008_add_approval_versioning.py --rollback
    python backend/db_migrations/008_add_approval_versioning.py --check
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

sys.path.insert(0, ".")
from backend.app.db.session import engine

MIGRATION_ID = "008_add_approval_versioning"

FORWARD_SQL = [
    """
    ALTER TABLE consultations
        ADD COLUMN IF NOT EXISTS approval_version INTEGER NOT NULL DEFAULT 1
    """,
    """
    ALTER TABLE consultations
        ADD COLUMN IF NOT EXISTS approved_content_hash VARCHAR(64)
    """,
]

ROLLBACK_SQL = [
    "ALTER TABLE consultations DROP COLUMN IF EXISTS approved_content_hash",
    "ALTER TABLE consultations DROP COLUMN IF EXISTS approval_version",
]

CHECK_SQL = """
SELECT COUNT(*) FROM information_schema.columns
WHERE table_name = 'consultations'
  AND column_name IN ('approval_version', 'approved_content_hash')
"""


def apply(conn) -> None:
    print(f"[{MIGRATION_ID}] Applying forward migration ...")
    for sql in FORWARD_SQL:
        conn.execute(text(sql))
    conn.commit()
    print(f"[{MIGRATION_ID}] Forward migration complete.")


def rollback(conn) -> None:
    print(f"[{MIGRATION_ID}] Rolling back migration ...")
    for sql in ROLLBACK_SQL:
        conn.execute(text(sql))
    conn.commit()
    print(f"[{MIGRATION_ID}] Rollback complete.")


def check(conn) -> bool:
    row = conn.execute(text(CHECK_SQL)).fetchone()
    exists = bool(row and row[0] == 2)
    print(f"[{MIGRATION_ID}] consultations approval versioning columns present: {exists}")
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
