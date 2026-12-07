"""
backend/db_migrations/010_add_claim_support_and_kb_sync.py

Migration: Add claim_support_json and claim_support_score columns to
consultations to distinguish structural citation coverage from clinician-judged
claim support (ICSACS Review Comment 1), and sync kb_documents from
kb_snapshot_v5.json.

Usage:
    python backend/db_migrations/010_add_claim_support_and_kb_sync.py --apply
    python backend/db_migrations/010_add_claim_support_and_kb_sync.py --rollback
    python backend/db_migrations/010_add_claim_support_and_kb_sync.py --check
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

sys.path.insert(0, ".")
from backend.app.db.session import SessionLocal, engine
from backend.scripts.sync_kb_documents import sync_kb_documents

MIGRATION_ID = "010_add_claim_support_and_kb_sync"

FORWARD_SQL = [
    """
    ALTER TABLE consultations
        ADD COLUMN IF NOT EXISTS claim_support_json JSON
    """,
    """
    ALTER TABLE consultations
        ADD COLUMN IF NOT EXISTS claim_support_score DOUBLE PRECISION
    """,
]

ROLLBACK_SQL = [
    "ALTER TABLE consultations DROP COLUMN IF EXISTS claim_support_score",
    "ALTER TABLE consultations DROP COLUMN IF EXISTS claim_support_json",
]

CHECK_SQL = """
SELECT COUNT(*) FROM information_schema.columns
WHERE table_name = 'consultations'
  AND column_name IN ('claim_support_json', 'claim_support_score')
"""


def apply(conn) -> None:
    print(f"[{MIGRATION_ID}] Applying forward migration ...")
    for sql in FORWARD_SQL:
        conn.execute(text(sql))
    conn.commit()
    db = SessionLocal()
    try:
        stats = sync_kb_documents(db)
        print(f"[{MIGRATION_ID}] Synced kb_documents: {stats}")
    finally:
        db.close()
    print(f"[{MIGRATION_ID}] Forward migration complete.")


def rollback(conn) -> None:
    print(f"[{MIGRATION_ID}] Rolling back migration ...")
    for sql in ROLLBACK_SQL:
        conn.execute(text(sql))
    conn.commit()
    print(f"[{MIGRATION_ID}] Rollback complete.")


def check(conn) -> bool:
    row = conn.execute(text(CHECK_SQL)).fetchone()
    cols_ok = bool(row and row[0] == 2)
    kb_count = conn.execute(text("SELECT COUNT(*) FROM kb_documents")).scalar() or 0
    print(f"[{MIGRATION_ID}] claim_support columns present: {cols_ok}, kb_documents rows: {kb_count}")
    return cols_ok and kb_count > 0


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
