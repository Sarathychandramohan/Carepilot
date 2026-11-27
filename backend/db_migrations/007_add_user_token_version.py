"""
backend/db_migrations/007_add_user_token_version.py

Migration: Add token_version column to users for refresh/access token revocation.

Usage:
    python backend/db_migrations/007_add_user_token_version.py --apply
    python backend/db_migrations/007_add_user_token_version.py --rollback
    python backend/db_migrations/007_add_user_token_version.py --check
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

sys.path.insert(0, ".")
from backend.app.db.session import engine

MIGRATION_ID = "007_add_user_token_version"

FORWARD_SQL = [
    """
    ALTER TABLE users
        ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1
    """,
]

ROLLBACK_SQL = [
    "ALTER TABLE users DROP COLUMN IF EXISTS token_version",
]

CHECK_SQL = """
SELECT COUNT(*) FROM information_schema.columns
WHERE table_name = 'users' AND column_name = 'token_version'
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
    exists = bool(row[0]) if row else False
    print(f"[{MIGRATION_ID}] users.token_version exists: {exists}")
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
