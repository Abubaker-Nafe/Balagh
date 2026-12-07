from datetime import datetime
from typing import Literal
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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DEMO_MUNICIPALITY = "demo"
PRIORITIES = ("low", "medium", "high", "critical")
FINISHED_DRAFT_STATES = ("submitted", "expired")
ReportStatus = Literal["open", "in_progress", "closed"]
REPORT_STATUS_LABELS: dict[ReportStatus, str] = {
    "open": "Open",
    "in_progress": "In progress",
    "closed": "Closed",
}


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
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))


class StaffSession(Base):
    __tablename__ = "staff_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff_users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MunicipalAudit(Base):
    __tablename__ = "municipal_audit"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("staff_users.id"))
    action: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[int] = mapped_column(BigInteger)
    before: Mapped[dict] = mapped_column(JSONB)
    after: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TelegramChat(Base):
    __tablename__ = "telegram_chats"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)


class CitizenAccount(Base):
    __tablename__ = "citizen_accounts"

    telegram_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("telegram_chats.id"), primary_key=True, autoincrement=False
    )
    locale: Mapped[str] = mapped_column(String(16), server_default="ar")
    blocked: Mapped[bool] = mapped_column(server_default=text("false"))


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
            "'voice_failed', 'location', 'confirm', 'submitted', 'expired')",
            name="report_drafts_state_check",
        ),
        Index(
            "one_open_draft_per_chat",
            "chat_id",
            unique=True,
            postgresql_where=text("state NOT IN ('submitted', 'expired')"),
        ),
        Index(
            "idle_draft_schedule",
            "expires_at",
            postgresql_where=text("state NOT IN ('submitted', 'expired')"),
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
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now() + interval '30 minutes'"),
    )
    cancel_requested: Mapped[bool] = mapped_column(server_default=text("false"))


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("category IN ('roads', 'water')"),
        CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180"
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')", name="report_priority"
        ),
        CheckConstraint("repaired_at >= created_at", name="report_repair_time"),
        CheckConstraint(
            "status IN ('open', 'in_progress', 'closed')", name="report_status"
        ),
        CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL) "
            "AND (closed_at IS NULL OR closed_at >= created_at)",
            name="report_close_time",
        ),
        Index("report_queue_scope", "municipality_id", "created_at"),
        Index(
            "report_history_scope",
            "municipality_id",
            "closed_at",
            "id",
            postgresql_where=text("status = 'closed'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    draft_id: Mapped[UUID] = mapped_column(ForeignKey("report_drafts.id"), unique=True)
    category: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(1000))
    latitude: Mapped[float] = mapped_column(Float(53))
    longitude: Mapped[float] = mapped_column(Float(53))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    provisional_department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id")
    )
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"), index=True)
    priority: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[ReportStatus] = mapped_column(String(16), server_default="open")
    status_version: Mapped[int] = mapped_column(server_default="1")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    repaired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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
    previous_assignee_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    new_assignee_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    reason: Mapped[str | None] = mapped_column(String(250))
    previous_priority: Mapped[str | None] = mapped_column(String(16))
    new_priority: Mapped[str | None] = mapped_column(String(16))
    previous_status: Mapped[ReportStatus | None] = mapped_column(String(16))
    new_status: Mapped[ReportStatus | None] = mapped_column(String(16))
    analysis_id: Mapped[int | None] = mapped_column(
        ForeignKey("triage_analyses.job_id"), unique=True
    )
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
            "kind IN ('message', 'transcribe', 'observe_photo', 'triage')",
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
    retry_from_attempt: Mapped[int] = mapped_column(default=0, server_default="0")
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    last_error: Mapped[str | None] = mapped_column(String(100))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TelegramDeliveryAttempt(Base):
    __tablename__ = "telegram_delivery_attempts"
    __table_args__ = (
        CheckConstraint("attempt > 0", name="telegram_delivery_attempt_number"),
        CheckConstraint(
            "outcome IN ('sent', 'retry', 'failed', 'lease_expired')",
            name="telegram_delivery_attempt_outcome",
        ),
    )

    job_id: Mapped[int] = mapped_column(ForeignKey("telegram_jobs.id"), primary_key=True)
    attempt: Mapped[int] = mapped_column(primary_key=True)
    outcome: Mapped[str] = mapped_column(String(16))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)


class TelegramDeliveryRetry(Base):
    __tablename__ = "telegram_delivery_retries"

    job_id: Mapped[int] = mapped_column(ForeignKey("telegram_jobs.id"), primary_key=True)
    attempts_before: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("staff_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PolicyRule(Base):
    __tablename__ = "policy_rules"
    __table_args__ = (
        UniqueConstraint("code", "version"),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')", name="policy_priority"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32))
    version: Mapped[str] = mapped_column(String(16))
    document: Mapped[str] = mapped_column(String(100))
    section: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(32))
    priority: Mapped[str] = mapped_column(String(16))
    conditions: Mapped[list[str]] = mapped_column(ARRAY(String(48)))
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class TriageAnalysis(Base):
    __tablename__ = "triage_analyses"

    job_id: Mapped[int] = mapped_column(
        ForeignKey("telegram_jobs.id"), primary_key=True
    )
    report_version: Mapped[int]
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    policy_rule_id: Mapped[int | None] = mapped_column(ForeignKey("policy_rules.id"))
    policy_snapshot: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    observations: Mapped[list[dict]] = mapped_column(JSONB)
    review_reason: Mapped[str | None] = mapped_column(String(200))


class DuplicateCandidate(Base):
    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        CheckConstraint(
            "semantic_similarity BETWEEN 0 AND 1",
            name="duplicate_semantic_similarity_range",
        ),
    )

    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("triage_analyses.job_id"), primary_key=True
    )
    matched_report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id"), primary_key=True
    )
    distance_meters: Mapped[int]
    minutes_apart: Mapped[int]
    text_similarity: Mapped[float]
    score: Mapped[float]
    semantic_similarity: Mapped[float | None]


class DuplicateDecision(Base):
    __tablename__ = "duplicate_decisions"
    __table_args__ = (
        CheckConstraint(
            "first_report_id < second_report_id", name="duplicate_pair_order"
        ),
        CheckConstraint("outcome IN ('linked', 'dismissed')", name="duplicate_outcome"),
    )

    first_report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id"), primary_key=True
    )
    second_report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id"), primary_key=True, index=True
    )
    analysis_id: Mapped[int] = mapped_column(ForeignKey("triage_analyses.job_id"))
    outcome: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[int] = mapped_column(ForeignKey("staff_users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
