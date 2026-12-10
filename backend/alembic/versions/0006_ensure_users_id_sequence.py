"""Ensure carepilot_consultations.users.id has an owned PostgreSQL sequence default.

Revision ID: 0006_ensure_users_id_sequence
Revises: 0005_doc_extract_and_webhooks
Create Date: 2026-12-10 20:45:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_ensure_users_id_sequence"
down_revision: Union[str, Sequence[str], None] = "0005_doc_extract_and_webhooks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    bind.execute(
        sa.text(
            """
            DO $$
            DECLARE
                seq_name TEXT;
                max_id BIGINT;
            BEGIN
                seq_name := pg_get_serial_sequence('users', 'id');
                IF seq_name IS NULL THEN
                    CREATE SEQUENCE IF NOT EXISTS users_id_seq;
                    ALTER SEQUENCE users_id_seq OWNED BY users.id;
                    ALTER TABLE users ALTER COLUMN id SET DEFAULT nextval('users_id_seq');
                    seq_name := pg_get_serial_sequence('users', 'id');
                END IF;
                SELECT COALESCE(MAX(id), 0) INTO max_id FROM users;
                IF max_id >= 1 THEN
                    PERFORM setval(seq_name, max_id, true);
                ELSE
                    PERFORM setval(seq_name, 1, false);
                END IF;
            END
            $$;
            """
        )
    )


def downgrade() -> None:
    # Keep users.id sequence default non-destructively when downgrading only to 0005;
    # table removal occurs when downgrading to base.
    pass
