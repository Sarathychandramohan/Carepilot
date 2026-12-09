"""Add document text extraction columns and appointment webhook audit columns

Revision ID: 0005_doc_extract_and_webhooks
Revises: 0004_align_consultations_indexes
Create Date: 2026-12-08 23:25:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_doc_extract_and_webhooks"
down_revision: Union[str, Sequence[str], None] = "0004_align_consultations_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("patient_documents", sa.Column("extracted_text", sa.Text(), nullable=True))
    op.add_column(
        "patient_documents",
        sa.Column("extraction_status", sa.String(30), nullable=False, server_default="pending"),
    )
    op.add_column("patient_documents", sa.Column("extraction_engine", sa.String(60), nullable=True))
    op.add_column("patient_documents", sa.Column("extracted_at", sa.DateTime(), nullable=True))

    op.add_column("appointments", sa.Column("external_booking_id", sa.String(120), nullable=True))
    op.add_column(
        "appointments",
        sa.Column(
            "external_booking_status",
            sa.String(40),
            nullable=False,
            server_default="not_configured",
        ),
    )
    op.add_column("appointments", sa.Column("webhook_last_event", sa.String(60), nullable=True))
    op.add_column("appointments", sa.Column("webhook_last_status", sa.String(30), nullable=True))
    op.add_column("appointments", sa.Column("webhook_last_attempt_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("appointments", "webhook_last_attempt_at")
    op.drop_column("appointments", "webhook_last_status")
    op.drop_column("appointments", "webhook_last_event")
    op.drop_column("appointments", "external_booking_status")
    op.drop_column("appointments", "external_booking_id")

    op.drop_column("patient_documents", "extracted_at")
    op.drop_column("patient_documents", "extraction_engine")
    op.drop_column("patient_documents", "extraction_status")
    op.drop_column("patient_documents", "extracted_text")
