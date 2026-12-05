from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DEMO_MUNICIPALITY = "demo"


class Base(DeclarativeBase):
    pass


class Municipality(Base):
    __tablename__ = "municipalities"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("municipality_id", "code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))


class StaffUser(Base):
    __tablename__ = "staff_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32))
    active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))


class TelegramChat(Base):
    __tablename__ = "telegram_chats"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)


class TelegramUpdate(Base):
    __tablename__ = "telegram_updates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Draft(Base):
    __tablename__ = "report_drafts"
    __table_args__ = (
        CheckConstraint(
            "state IN ('category', 'description', 'transcribing', 'voice_review', "
            "'voice_failed', 'location', 'confirm', 'submitted')",
            name="report_drafts_state_check",
        ),
        Index(
            "one_open_draft_per_chat",
            "chat_id",
            unique=True,
            postgresql_where=text("state <> 'submitted'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    chat_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("telegram_chats.id"))
    state: Mapped[str] = mapped_column(String(16))
    version: Mapped[int] = mapped_column(default=1)
    category: Mapped[str | None] = mapped_column(String(32))
    description: Mapped[str | None] = mapped_column(String(1000))
    voice_file_id: Mapped[str | None] = mapped_column(String(512))
    transcript: Mapped[str | None] = mapped_column(String(1000))
    photo_file_id: Mapped[str | None] = mapped_column(String(512))
    latitude: Mapped[float | None] = mapped_column(Float(53))
    longitude: Mapped[float | None] = mapped_column(Float(53))


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("category IN ('roads', 'water')"),
        CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180"
        ),
        Index("report_queue_scope", "municipality_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    draft_id: Mapped[UUID] = mapped_column(ForeignKey("report_drafts.id"), unique=True)
    category: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(1000))
    latitude: Mapped[float] = mapped_column(Float(53))
    longitude: Mapped[float] = mapped_column(Float(53))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    @property
    def reference(self) -> str:
        return f"BLG-{self.id:06d}"


class ReportEvent(Base):
    __tablename__ = "report_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("reports.id"), index=True
    )
    action: Mapped[str] = mapped_column(String(32))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    previous_department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id")
    )
    new_department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReportPhoto(Base):
    __tablename__ = "report_photos"

    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), primary_key=True)
    telegram_file_id: Mapped[str | None] = mapped_column(String(512))
    jpeg_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    observation: Mapped[str | None] = mapped_column(String(1000))


class TelegramJob(Base):
    __tablename__ = "telegram_jobs"
    __table_args__ = (
        CheckConstraint("state IN ('pending', 'sending', 'sent', 'failed')"),
        CheckConstraint(
            "kind IN ('message', 'transcribe', 'observe_photo')",
            name="telegram_job_kind",
        ),
        Index("telegram_job_schedule", "state", "run_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_key: Mapped[str] = mapped_column(String(80), unique=True)
    report_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("reports.id"), index=True
    )
    payload: Mapped[dict] = mapped_column(JSONB)
    kind: Mapped[str] = mapped_column(
        String(16), default="message", server_default="message"
    )
    state: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    last_error: Mapped[str | None] = mapped_column(String(100))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
