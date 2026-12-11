"""create telemed_sessions

Revision ID: 6d153956a0e0
Revises: 
Create Date: 2026-12-06 19:18:48.833094
"""
from alembic import op
import sqlalchemy as sa


revision = '6d153956a0e0'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telemed_sessions",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("patient_code", sa.Text, nullable=False),
        sa.Column("doctor", sa.Text, nullable=False),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_min", sa.Integer, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.CheckConstraint("length(patient_code) BETWEEN 1 AND 64", name="ck_patient_code_len"),
        sa.CheckConstraint("length(doctor) BETWEEN 1 AND 128", name="ck_doctor_len"),
        sa.CheckConstraint("channel IN ('video','audio','chat')", name="ck_channel"),
        sa.CheckConstraint("duration_min > 0 AND duration_min <= 90", name="ck_duration"),
        sa.CheckConstraint(
            "status IN ('scheduled','in_progress','completed','cancelled','no_show')",
            name="ck_status",
        ),
    )
    op.create_index("telemed_sessions_channel_id_idx", "telemed_sessions", ["channel", "id"])


def downgrade() -> None:
    op.drop_index("telemed_sessions_channel_id_idx", table_name="telemed_sessions")
    op.drop_table("telemed_sessions")
