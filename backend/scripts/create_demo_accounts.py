"""
D:\\CarePilotAI\\backend\\scripts\\create_demo_accounts.py

Creates demo accounts in carepilot_v3:
- 1 Doctor account ('doctor.demo@carepilot.local')
- 5 Patient accounts linked to 5 alive complex patients from patient_picker (complex_patients.json)
Passwords:
- Read from DEMO_PASSWORD environment variable if set, otherwise defaults to a secure generation
  or prompt. NEVER printed in plain text.
- Passwords are salted and hashed using bcrypt (or hashlib pbkdf2_sha256).
- Stored safely in carepilot_v3.users table.
"""
from __future__ import annotations

import hashlib
import getpass
import json
import os
import secrets
from pathlib import Path
import sys
import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
from backend.app.core.settings import settings
COMPLEX_PATIENTS_PATH = PROJECT_ROOT / "data" / "manifests" / "complex_patients.json"


def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256 salted hash."""
    salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations=100_000,
    ).hex()
    return f"pbkdf2:sha256:100000${salt}${pw_hash}"


def main():
    dsn = settings.consult_db_url.replace("postgresql+psycopg2://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")

    # Never embed or print a reusable demo credential in source. Automation may
    # provide DEMO_PASSWORD; interactive provisioning prompts securely.
    demo_password = os.environ.get("DEMO_PASSWORD") or getpass.getpass(
        "Demo account password (minimum 12 characters): "
    )
    if len(demo_password) < 12:
        raise ValueError("DEMO_PASSWORD must contain at least 12 characters")

    # Load 5 alive patients from complex_patients.json
    with open(COMPLEX_PATIENTS_PATH, "r", encoding="utf-8") as f:
        complex_patients = json.load(f)["patients"][:5]

    print("=" * 80)
    print("CarePilot AI — Demo Account Provisioning (1 Doctor, 5 Patients)")
    print("=" * 80)

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT column_name, data_type, is_nullable
                FROM information_schema.columns
                WHERE table_name = 'users'
            """)
            cols = cur.fetchall()
            print("Existing users table columns:")
            for c in cols:
                print(f"  {c[0]} ({c[1]}, nullable={c[2]})")

            # Check existing columns
            existing_col_names = {c[0] for c in cols}
            if "password_hash" not in existing_col_names:
                cur.execute("ALTER TABLE users ADD COLUMN password_hash VARCHAR(255);")
            if "patient_id" not in existing_col_names:
                cur.execute("ALTER TABLE users ADD COLUMN patient_id VARCHAR(36);")
            if "is_active" not in existing_col_names:
                cur.execute("ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT TRUE;")

            accounts_created = []

            # 1. Doctor account (id is integer, let's use 1001 for doctor, 1002..1006 for patients)
            doc_id = 1001
            doc_user = "dr_chen"
            doc_email = "doctor.demo@carepilot.local"
            doc_hash = hash_password(demo_password)
            cur.execute("""
                INSERT INTO users (id, username, email, full_name, role, password_hash, patient_id, is_active)
                VALUES (%s, %s, %s, %s, %s, %s, NULL, TRUE)
                ON CONFLICT (id) DO UPDATE
                SET username = EXCLUDED.username,
                    email = EXCLUDED.email,
                    full_name = EXCLUDED.full_name,
                    role = EXCLUDED.role,
                    password_hash = EXCLUDED.password_hash,
                    patient_id = EXCLUDED.patient_id,
                    is_active = EXCLUDED.is_active
            """, (doc_id, doc_user, doc_email, "Dr. Sarah Chen, MD", "doctor", doc_hash))
            accounts_created.append({
                "id": doc_id,
                "username": doc_user,
                "role": "doctor",
                "email": doc_email,
                "name": "Dr. Sarah Chen, MD",
                "linked_patient_id": "N/A",
                "hash_algorithm": "pbkdf2:sha256:100000",
            })

            # 2. 5 Patient accounts
            for idx, p in enumerate(complex_patients, 1):
                u_id = 1001 + idx
                first_name = p["first_name"]
                last_name = p["last_name"]
                username = f"pat_{first_name.lower()}_{last_name.lower()}"
                p_email = f"patient.{first_name.lower()}.{last_name.lower()}@carepilot.local"
                p_hash = hash_password(demo_password)
                pat_id = p["patient_id"]

                cur.execute("""
                    INSERT INTO users (id, username, email, full_name, role, password_hash, patient_id, is_active)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE)
                    ON CONFLICT (id) DO UPDATE
                    SET username = EXCLUDED.username,
                        email = EXCLUDED.email,
                        full_name = EXCLUDED.full_name,
                        role = EXCLUDED.role,
                        password_hash = EXCLUDED.password_hash,
                        patient_id = EXCLUDED.patient_id,
                        is_active = EXCLUDED.is_active
                """, (u_id, username, p_email, f"{first_name} {last_name}", "patient", p_hash, pat_id))

                accounts_created.append({
                    "id": u_id,
                    "username": username,
                    "role": "patient",
                    "email": p_email,
                    "name": f"{first_name} {last_name}",
                    "linked_patient_id": pat_id,
                    "hash_algorithm": "pbkdf2:sha256:100000",
                })

            # Keep Postgres serial sequence aligned with explicit 1001..1006 user IDs
            cur.execute("""
                SELECT setval(
                    pg_get_serial_sequence('users', 'id'),
                    COALESCE((SELECT MAX(id) FROM users), 1),
                    EXISTS(SELECT 1 FROM users)
                );
            """)

            conn.commit()

            # Verify rows in users table
            cur.execute("""
                SELECT id, username, role, email, patient_id, full_name, SUBSTRING(password_hash FROM 1 FOR 25) || '...'
                FROM users
                WHERE id >= 1001
                ORDER BY role DESC, id ASC
            """)
            db_rows = cur.fetchall()

    print(f"\n[OK] Provisioned {len(accounts_created)} demo accounts in carepilot_v3.users:\n")
    print(f"{'ID':<6} | {'Username':<22} | {'Role':<8} | {'Email':<45} | {'Patient ID'}")
    print("-" * 125)
    for row in db_rows:
        pid = row[4] if row[4] else "N/A"
        print(f"{row[0]:<6} | {row[1]:<22} | {row[2]:<8} | {row[3]:<45} | {pid}")
    print("-" * 125)
    print("[OK] Passwords salted & hashed (pbkdf2:sha256:100000). Raw password never logged or stored.")
    print("=" * 80)


if __name__ == "__main__":
    main()
