"""Add AI/patient appointment scheduling timestamps and OIDC subject binding

Revision ID: 0002_scheduling_and_oidc_subject
Revises: 0001_consultations_baseline
Create Date: 2026-12-08 22:06:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_scheduling_and_oidc_subject"
down_revision: Union[str, Sequence[str], None] = "0001_consultations_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("appointments", sa.Column("ai_suggested_start_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("appointments", sa.Column("patient_suggested_start_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("oidc_subject", sa.String(255), nullable=True))
    op.create_index(
        "ix_users_oidc_subject",
        "users",
        ["oidc_subject"],
        unique=True,
        postgresql_where=sa.text("oidc_subject IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_users_oidc_subject", table_name="users")
    op.drop_column("users", "oidc_subject")
    op.drop_column("appointments", "patient_suggested_start_at")
    op.drop_column("appointments", "ai_suggested_start_at")
