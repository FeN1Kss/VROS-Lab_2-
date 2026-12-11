from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Identity, Index, Integer, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TelemedSession(Base):
    __tablename__ = "telemed_sessions"
    __table_args__ = (
        CheckConstraint("length(patient_code) BETWEEN 1 AND 64", name="ck_patient_code_len"),
        CheckConstraint("length(doctor) BETWEEN 1 AND 128", name="ck_doctor_len"),
        CheckConstraint("channel IN ('video','audio','chat')", name="ck_channel"),
        CheckConstraint("duration_min > 0 AND duration_min <= 90", name="ck_duration"),
        CheckConstraint(
            "status IN ('scheduled','in_progress','completed','cancelled','no_show')",
            name="ck_status",
        ),
        Index("telemed_sessions_channel_id_idx", "channel", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    patient_code: Mapped[str] = mapped_column(Text)
    doctor: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_min: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
