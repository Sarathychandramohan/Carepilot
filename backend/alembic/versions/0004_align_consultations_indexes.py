"""Align SQLAlchemy index=True indexes across consultations, consultation_replies, and patient_documents

Revision ID: 0004_align_consultations_indexes
Revises: 0003_document_storage_and_scan
Create Date: 2026-12-08 23:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0004_align_consultations_indexes"
down_revision: Union[str, Sequence[str], None] = "0003_document_storage_and_scan"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEX_SPECS: tuple[tuple[str, str, list[str]], ...] = (
    ("ix_consultations_patient_id", "consultations", ["patient_id"]),
    ("ix_consultations_eval_run_id", "consultations", ["eval_run_id"]),
    ("ix_consultations_eval_query_id", "consultations", ["eval_query_id"]),
    ("ix_consultation_replies_consultation_id", "consultation_replies", ["consultation_id"]),
    ("ix_consultation_replies_patient_id", "consultation_replies", ["patient_id"]),
    ("ix_patient_documents_patient_id", "patient_documents", ["patient_id"]),
)


def upgrade() -> None:
    for idx_name, table_name, cols in _INDEX_SPECS:
        op.create_index(idx_name, table_name, cols, unique=False, if_not_exists=True)


def downgrade() -> None:
    for idx_name, table_name, _cols in reversed(_INDEX_SPECS):
        op.drop_index(idx_name, table_name=table_name, if_exists=True)
