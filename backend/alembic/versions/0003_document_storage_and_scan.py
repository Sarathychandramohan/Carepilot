"""Add object storage backend, SHA-256 integrity, and malware scan metadata on patient_documents

Revision ID: 0003_document_storage_and_scan
Revises: 0002_scheduling_and_oidc_subject
Create Date: 2026-12-08 22:47:30
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_document_storage_and_scan"
down_revision: Union[str, Sequence[str], None] = "0002_scheduling_and_oidc_subject"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "patient_documents",
        sa.Column("storage_backend", sa.String(20), nullable=False, server_default="local"),
    )
    op.add_column("patient_documents", sa.Column("sha256_checksum", sa.String(64), nullable=True))
    op.add_column(
        "patient_documents",
        sa.Column("scan_status", sa.String(30), nullable=False, server_default="clean"),
    )
    op.add_column("patient_documents", sa.Column("scan_engine", sa.String(60), nullable=True))
    op.add_column("patient_documents", sa.Column("scanned_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("patient_documents", "scanned_at")
    op.drop_column("patient_documents", "scan_engine")
    op.drop_column("patient_documents", "scan_status")
    op.drop_column("patient_documents", "sha256_checksum")
    op.drop_column("patient_documents", "storage_backend")
