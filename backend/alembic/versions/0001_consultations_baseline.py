"""Baseline schema for CarePilot consultations database

Revision ID: 0001_consultations_baseline
Revises: 
Create Date: 2026-12-08 22:05:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_consultations_baseline"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(255), nullable=False, unique=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("full_name", sa.String(255), nullable=True),
        sa.Column("role", sa.String(50), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("patient_id", sa.String(36), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column("token_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
    )

    op.create_table(
        "consultations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("patient_id", sa.String(36), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("query_received_at", sa.DateTime(), server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
        sa.Column("redflag_hit_type", sa.String(20), nullable=True),
        sa.Column("redflag_category", sa.String(100), nullable=True),
        sa.Column("redflag_soft_hits", sa.JSON(), nullable=True),
        sa.Column("normalized_query", sa.Text(), nullable=True),
        sa.Column("normalization_trace", sa.JSON(), nullable=True),
        sa.Column("intent", sa.String(50), nullable=True),
        sa.Column("intent_prob", sa.Float(), nullable=True),
        sa.Column("intent_probs_json", sa.JSON(), nullable=True),
        sa.Column("urgency", sa.String(10), nullable=True),
        sa.Column("urgency_score", sa.Float(), nullable=True),
        sa.Column("urgency_probs_json", sa.JSON(), nullable=True),
        sa.Column("urgency_final", sa.String(10), nullable=True),
        sa.Column("urgency_agreement", sa.String(20), nullable=True),
        sa.Column("ehr_chunks_json", sa.JSON(), nullable=True),
        sa.Column("kb_chunks_json", sa.JSON(), nullable=True),
        sa.Column("retrieval_config", sa.String(30), nullable=True),
        sa.Column("ablation_arm", sa.String(30), nullable=True),
        sa.Column("retrieval_trace_json", sa.JSON(), nullable=True),
        sa.Column("patient_ehr_mismatch_flag", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("missing_context_flag", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("outlier_chunk_count", sa.Integer(), server_default=sa.text("0")),
        sa.Column("ai_draft_json", sa.JSON(), nullable=True),
        sa.Column("llm_model", sa.String(100), nullable=True),
        sa.Column("prompt_version", sa.String(20), nullable=True),
        sa.Column("generation_latency_ms", sa.Integer(), nullable=True),
        sa.Column("llm_urgency_self_reported", sa.String(10), nullable=True),
        sa.Column("edit_memory_used", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("edit_memory_json", sa.JSON(), nullable=True),
        sa.Column("faithfulness_score", sa.Float(), nullable=True),
        sa.Column("faithfulness_details", sa.JSON(), nullable=True),
        sa.Column("citation_validity_score", sa.Float(), nullable=True),
        sa.Column("citation_entailment_score", sa.Float(), nullable=True),
        sa.Column("validation_status", sa.String(40), nullable=True),
        sa.Column("has_outlier_only_sentence", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("thread_status", sa.String(30), server_default="awaiting_doctor"),
        sa.Column("is_high_priority", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("is_red_flag_override", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("is_eval", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("doctor_action", sa.String(20), nullable=True),
        sa.Column("reject_reason", sa.String(50), nullable=True),
        sa.Column("final_response", sa.Text(), nullable=True),
        sa.Column("messages_json", sa.JSON(), nullable=True),
        sa.Column("edit_distance_chars", sa.Integer(), nullable=True),
        sa.Column("edit_distance_words", sa.Integer(), nullable=True),
        sa.Column("consultation_edit_weight", sa.Float(), nullable=True),
        sa.Column("edit_categories_json", sa.JSON(), nullable=True),
        sa.Column("doctor_review_seconds", sa.Integer(), nullable=True),
        sa.Column("doctor_reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("edr_char", sa.Float(), nullable=True),
        sa.Column("edr_word", sa.Float(), nullable=True),
        sa.Column("patient_notified_at", sa.DateTime(), nullable=True),
        sa.Column("delivered_at", sa.DateTime(), nullable=True),
        sa.Column("approval_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("approved_content_hash", sa.String(64), nullable=True),
        sa.Column("claim_support_json", sa.JSON(), nullable=True),
        sa.Column("claim_support_score", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
        sa.Column("eval_run_id", sa.Integer(), nullable=True),
        sa.Column("skip_reason", sa.String(50), nullable=True),
        sa.Column("eval_query_id", sa.String(64), nullable=True),
    )
    op.create_index("idx_consult_patient_id", "consultations", ["patient_id"])
    op.create_index("idx_consult_thread_eval", "consultations", ["thread_status", "is_eval"])

    op.create_table(
        "consultation_replies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "consultation_id",
            sa.String(36),
            sa.ForeignKey("consultations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("patient_id", sa.String(36), nullable=False),
        sa.Column("sender_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("sender_role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
        sa.CheckConstraint("sender_role IN ('patient', 'doctor')", name="ck_consultation_replies_role"),
    )
    op.create_index(
        "idx_consultation_replies_consult_created",
        "consultation_replies",
        ["consultation_id", "created_at"],
    )

    op.create_table(
        "appointments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("patient_id", sa.String(36), nullable=False),
        sa.Column("doctor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("consultation_id", sa.String(36), sa.ForeignKey("consultations.id"), nullable=False),
        sa.Column("proposed_start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("follow_up_window", sa.String(100), nullable=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="recommended"),
        sa.Column("recommendation_note", sa.Text(), nullable=True),
        sa.Column("patient_response_note", sa.Text(), nullable=True),
        sa.Column("recommended_at", sa.DateTime(), nullable=False, server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
        sa.Column("patient_responded_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
        sa.UniqueConstraint("consultation_id", name="uq_appointments_consultation_id"),
        sa.CheckConstraint(
            "status IN ('recommended', 'patient_confirmed', 'patient_declined', 'cancelled')",
            name="ck_appointments_status",
        ),
        sa.CheckConstraint(
            "proposed_start_at IS NOT NULL OR NULLIF(BTRIM(follow_up_window), '') IS NOT NULL",
            name="ck_appointments_time_or_window",
        ),
        sa.CheckConstraint(
            "(status IN ('patient_confirmed', 'patient_declined') AND patient_responded_at IS NOT NULL) "
            "OR (status NOT IN ('patient_confirmed', 'patient_declined'))",
            name="ck_appointments_patient_response_time",
        ),
    )
    op.create_index(
        "idx_appointments_patient_status",
        "appointments",
        ["patient_id", "status", sa.text("updated_at DESC")],
    )
    op.create_index(
        "idx_appointments_doctor_status",
        "appointments",
        ["doctor_user_id", "status", sa.text("updated_at DESC")],
    )

    op.create_table(
        "patient_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("patient_id", sa.String(36), nullable=False),
        sa.Column("uploaded_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("category", sa.String(50), nullable=False, server_default="other"),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("(now() AT TIME ZONE 'UTC')")),
    )
    op.create_index(
        "idx_patient_documents_patient_created",
        "patient_documents",
        ["patient_id", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("idx_patient_documents_patient_created", table_name="patient_documents")
    op.drop_table("patient_documents")
    op.drop_index("idx_appointments_doctor_status", table_name="appointments")
    op.drop_index("idx_appointments_patient_status", table_name="appointments")
    op.drop_table("appointments")
    op.drop_index("idx_consultation_replies_consult_created", table_name="consultation_replies")
    op.drop_table("consultation_replies")
    op.drop_index("idx_consult_thread_eval", table_name="consultations")
    op.drop_index("idx_consult_patient_id", table_name="consultations")
    op.drop_table("consultations")
    op.drop_table("users")
