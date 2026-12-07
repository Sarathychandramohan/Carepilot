"""
backend/db_migrations/009_add_appointments_table.py

Migration: Create the appointments table (and its constraints/indexes) matching
backend/app/db/models_v3.py Appointment.

Usage:
    python backend/db_migrations/009_add_appointments_table.py --apply
    python backend/db_migrations/009_add_appointments_table.py --rollback
    python backend/db_migrations/009_add_appointments_table.py --check
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

sys.path.insert(0, ".")
from backend.app.db.models_v3 import Appointment
from backend.app.db.session import engine

MIGRATION_ID = "009_add_appointments_table"

CHECK_SQL = """
SELECT COUNT(*) FROM information_schema.tables
WHERE table_schema = 'public' AND table_name = 'appointments'
"""


def apply(conn) -> None:
    print(f"[{MIGRATION_ID}] Creating appointments table ...")
    Appointment.__table__.create(bind=conn, checkfirst=True)
    conn.commit()
    print(f"[{MIGRATION_ID}] Forward migration complete.")


def rollback(conn) -> None:
    print(f"[{MIGRATION_ID}] Dropping appointments table ...")
    conn.execute(text("DROP TABLE IF EXISTS appointments"))
    conn.commit()
    print(f"[{MIGRATION_ID}] Rollback complete.")


def check(conn) -> bool:
    row = conn.execute(text(CHECK_SQL)).fetchone()
    exists = bool(row and row[0])
    print(f"[{MIGRATION_ID}] appointments exists: {exists}")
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
