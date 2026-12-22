# SQLAlchemy application entities and database constraints for identities, reports, audit history, jobs and AI results.
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Numeric,
    String,
    UniqueConstraint,
    case,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from balagh.triage.embeddings import EMBEDDING_DIMENSIONS

DEMO_MUNICIPALITY = "demo"
PRIORITIES = ("low", "medium", "high", "critical")
REVIEW_TARGET_STATUSES = ("submitted", "under_review")
RESOLUTION_TARGET_STATUSES = ("accepted", "in_progress", "resolved")
FINISHED_DRAFT_STATES = ("submitted", "expired")
DemoStatus = Literal["open", "in_progress", "closed"]
ReportStatus = Literal[
    "open", "submitted", "under_review", "needs_information", "accepted",
    "in_progress", "resolved", "rejected", "closed",
]
DEMO_STATUS_LABELS = {"open": "Open", "in_progress": "In progress", "closed": "Closed"}
REPORT_STATUS_LABELS: dict[ReportStatus, str] = {
    **DEMO_STATUS_LABELS,
    "submitted": "Submitted",
    "under_review": "Under review",
    "needs_information": "Needs information",
    "accepted": "Accepted",
    "resolved": "Resolved",
    "rejected": "Rejected",
}


class Base(DeclarativeBase):
    pass


class Municipality(Base):
    __tablename__ = "municipalities"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))


class MunicipalAISettings(Base):
    __tablename__ = "municipal_ai_settings"

    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"), primary_key=True)
    transcription: Mapped[bool] = mapped_column(server_default=text("true"))
    photo_observation: Mapped[bool] = mapped_column(server_default=text("true"))
    evidence_and_priority: Mapped[bool] = mapped_column(server_default=text("true"))
    semantic_duplicates: Mapped[bool] = mapped_column(server_default=text("true"))
    public_policy_answers: Mapped[bool] = mapped_column(server_default=text("true"))
    staff_policy_search: Mapped[bool] = mapped_column(server_default=text("true"))


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("municipality_id", "code"),
        UniqueConstraint("municipality_id", "id", name="department_municipality_identity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))


class ReportCategory(Base):
    __tablename__ = "report_categories"
    __table_args__ = (
        UniqueConstraint("municipality_id", "code"),
        ForeignKeyConstraint(
            ["municipality_id", "department_id"],
            ["departments.municipality_id", "departments.id"],
            name="category_municipal_department",
        ),
        CheckConstraint("code ~ '^[a-z][a-z0-9_-]{0,19}$'", name="category_code"),
        CheckConstraint(
            "review_hours BETWEEN 1 AND 8760 AND resolution_hours BETWEEN 1 AND 8760",
            name="category_target_hours",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100))
    arabic_name: Mapped[str] = mapped_column(String(60))
    active: Mapped[bool] = mapped_column(server_default=text("false"))
    department_id: Mapped[int | None]
    review_hours: Mapped[int] = mapped_column(server_default="48")
    resolution_hours: Mapped[int] = mapped_column(server_default="168")
    resolution_evidence_required: Mapped[bool] = mapped_column(server_default=text("false"))


class StaffUser(Base):
    __tablename__ = "staff_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))


# Stores server-side sessions so expiry and revocation apply to existing browser cookies.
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


class ProviderRequest(Base):
    __tablename__ = "provider_requests"
    __table_args__ = (
        Index("provider_requests_budget", "provider", "requested_at"),
        Index("provider_requests_municipal_review", "municipality_id", "requested_at"),
        CheckConstraint("operation IN ('transcription', 'vision', 'triage', 'knowledge')", name="provider_request_operation"),
        CheckConstraint("outcome IN ('reserved', 'responded', 'failed')", name="provider_request_outcome"),
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0",
            name="provider_request_token_counts",
        ),
        CheckConstraint(
            "audio_seconds >= 0 AND estimated_cost_usd >= 0",
            name="provider_request_usage_amounts",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    provider: Mapped[str] = mapped_column(String(24))
    model: Mapped[str] = mapped_column(String(160))
    operation: Mapped[str] = mapped_column(String(16))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(16), server_default="reserved")
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    audio_seconds: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))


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


class WebsiteLoginToken(Base):
    __tablename__ = "website_login_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizen_accounts.telegram_user_id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CitizenWebSession(Base):
    __tablename__ = "citizen_web_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizen_accounts.telegram_user_id"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TelegramUpdate(Base):
    __tablename__ = "telegram_updates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# Holds Telegram intake progress until the citizen confirms or cancels.
class Draft(Base):
    __tablename__ = "report_drafts"
    __table_args__ = (
        CheckConstraint(
            "state IN ('category', 'description', 'transcribing', 'voice_review', "
            "'voice_failed', 'location', 'photos', 'loc_clarify', 'detail_clarify', "
            "'confirm', 'submitted', 'expired')",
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
    input_method: Mapped[str | None] = mapped_column(String(16))
    pilot_workflow: Mapped[bool] = mapped_column(server_default=text("false"))
    voice_file_id: Mapped[str | None] = mapped_column(String(512))
    transcript: Mapped[str | None] = mapped_column(String(1000))
    photo_file_id: Mapped[str | None] = mapped_column(String(512))
    extra_photo_file_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String(512)), default=list, server_default="{}",
    )

    latitude: Mapped[float | None] = mapped_column(Float(53))
    longitude: Mapped[float | None] = mapped_column(Float(53))
    written_location: Mapped[str | None] = mapped_column(String(500))
    written_location_usable: Mapped[bool] = mapped_column(server_default=text("false"))
    detail_rounds: Mapped[int] = mapped_column(server_default="0")
    details_missing: Mapped[bool] = mapped_column(server_default=text("false"))
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now() + interval '30 minutes'"),
    )
    cancel_requested: Mapped[bool] = mapped_column(server_default=text("false"))

    @property
    def photo_file_ids(self) -> list[str]:
        return [self.photo_file_id, *self.extra_photo_file_ids] if self.photo_file_id else []

    def set_photo_file_ids(self, file_ids: list[str]) -> None:
        self.photo_file_id = file_ids[0] if file_ids else None
        self.extra_photo_file_ids = file_ids[1:]

    @property
    def has_location(self) -> bool:
        return self.latitude is not None or self.written_location is not None


# Represents the durable municipal issue, official workflow state and its current assignment.
class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180"
        ),
        CheckConstraint(
            "(location_kind = 'pin' AND latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND written_location IS NULL) OR "
            "(pilot_workflow AND location_kind IN ('written', 'unclear') AND latitude IS NULL "
            "AND longitude IS NULL AND written_location IS NOT NULL)",
            name="report_location_kind",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')", name="report_priority"
        ),
        CheckConstraint("repaired_at >= created_at", name="report_repair_time"),
        CheckConstraint(
            "(NOT pilot_workflow AND status IN ('open', 'in_progress', 'closed')) OR "
            "(pilot_workflow AND status IN ('submitted', 'under_review', "
            "'needs_information', 'accepted', 'in_progress', 'resolved', 'rejected', 'closed'))",
            name="report_status",
        ),
        CheckConstraint(
            "(pilot_workflow AND status = 'closed') = (closure_type IS NOT NULL) AND "
            "(closure_type IS NULL OR closure_type IN "
            "('no_response', 'administrative', 'verified', 'duplicate_linked'))",
            name="report_closure_type",
        ),
        CheckConstraint(
            "NOT pilot_workflow OR (citizen_id IS NOT NULL AND resolution_target_hours IS NOT NULL "
            "AND resolution_target_hours BETWEEN 1 AND 8760)",
            name="report_pilot_target",
        ),
        CheckConstraint(
            "(status = 'needs_information') = (information_due_at IS NOT NULL)",
            name="report_information_deadline",
        ),
        CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL) "
            "AND (closed_at IS NULL OR closed_at >= created_at)",
            name="report_close_time",
        ),
        Index("report_queue_scope", "municipality_id", "created_at"),
        Index(
            "report_information_schedule", "information_due_at",
            postgresql_where=text("status = 'needs_information'"),
        ),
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
    citizen_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("citizen_accounts.telegram_user_id"), index=True,
    )
    input_method: Mapped[str | None] = mapped_column(String(16))
    latitude: Mapped[float | None] = mapped_column(Float(53))
    longitude: Mapped[float | None] = mapped_column(Float(53))
    location_kind: Mapped[str] = mapped_column(String(16), server_default="pin")
    written_location: Mapped[str | None] = mapped_column(String(500))
    details_missing: Mapped[bool] = mapped_column(server_default=text("false"))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    provisional_department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id")
    )
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"), index=True)
    priority: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[ReportStatus] = mapped_column(String(20), server_default="open")
    pilot_workflow: Mapped[bool] = mapped_column(server_default=text("false"))
    status_version: Mapped[int] = mapped_column(server_default="1")
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    review_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_target_hours: Mapped[int | None]
    information_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closure_type: Mapped[str | None] = mapped_column(String(20))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    repaired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    @property
    def reference(self) -> str:
        return f"BLG-{self.id:06d}"

    @hybrid_property
    def operational_due_at(self) -> datetime | None:
        if self.status in REVIEW_TARGET_STATUSES:
            return self.review_due_at
        if self.status in RESOLUTION_TARGET_STATUSES:
            return self.resolution_due_at
        return None

    @operational_due_at.inplace.expression
    @classmethod
    def _operational_due_at_expression(cls):
        return case(
            (cls.status.in_(REVIEW_TARGET_STATUSES), cls.review_due_at),
            (cls.status.in_(RESOLUTION_TARGET_STATUSES), cls.resolution_due_at),
        )


# Append-only business history for staff and citizen actions affecting a report.
class ReportEvent(Base):
    __tablename__ = "report_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("reports.id"), index=True
    )
    action: Mapped[str] = mapped_column(String(32))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    actor_citizen_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("citizen_accounts.telegram_user_id")
    )
    previous_department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id")
    )
    new_department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    previous_assignee_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    new_assignee_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    reason: Mapped[str | None] = mapped_column(String(1000))
    previous_priority: Mapped[str | None] = mapped_column(String(16))
    new_priority: Mapped[str | None] = mapped_column(String(16))
    previous_status: Mapped[ReportStatus | None] = mapped_column(String(20))
    new_status: Mapped[ReportStatus | None] = mapped_column(String(20))
    closure_type: Mapped[str | None] = mapped_column(String(20))
    analysis_id: Mapped[int | None] = mapped_column(
        ForeignKey("triage_analyses.job_id"), unique=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReportPhoto(Base):
    __tablename__ = "report_photos"
    __table_args__ = (CheckConstraint("position BETWEEN 1 AND 3", name="report_photo_position"),)

    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True, server_default="1")
    telegram_file_id: Mapped[str | None] = mapped_column(String(512))
    jpeg_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    observation: Mapped[str | None] = mapped_column(String(1000))


class ResolutionPhoto(Base):
    __tablename__ = "resolution_photos"
    __table_args__ = (CheckConstraint("kind IN ('before', 'after')", name="resolution_photo_kind"),)

    event_id: Mapped[int] = mapped_column(ForeignKey("report_events.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    jpeg_bytes: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class CitizenFeedback(Base):
    __tablename__ = "citizen_feedback"
    __table_args__ = (CheckConstraint("rating BETWEEN 1 AND 5", name="citizen_feedback_rating"),)

    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), primary_key=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizen_accounts.telegram_user_id"))
    rating: Mapped[int]
    comment: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# Persists the work item, state, lease, payload and bounded retry metadata.
class TelegramJob(Base):
    __tablename__ = "telegram_jobs"
    __table_args__ = (
        CheckConstraint("state IN ('pending', 'sending', 'sent', 'failed')"),
        CheckConstraint(
            "kind IN ('message', 'transcribe', 'observe_photo', 'triage', 'staff_policy', 'staff_analytics', 'jenin_sync')",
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


class WorkerCheckIn(Base):
    __tablename__ = "worker_check_ins"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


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


# Stores versioned advisory analysis separately from staff-approved official report fields.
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


class ReportEmbedding(Base):
    __tablename__ = "report_embeddings"
    __table_args__ = (Index("report_embeddings_model_input", "model_version", "input_sha256"),)

    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), primary_key=True)
    model_version: Mapped[str] = mapped_column(String(160), primary_key=True)
    input_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIMENSIONS))


class DuplicateCandidate(Base):
    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        CheckConstraint(
            "semantic_similarity BETWEEN 0 AND 1",
            name="duplicate_semantic_similarity_range",
        ),
        CheckConstraint("location_similarity BETWEEN 0 AND 1", name="duplicate_location_similarity_range"),
    )

    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("triage_analyses.job_id"), primary_key=True
    )
    matched_report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id"), primary_key=True
    )
    distance_meters: Mapped[int | None]
    location_similarity: Mapped[float | None]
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


class ReportRelationship(Base):
    __tablename__ = "report_relationships"
    __table_args__ = (CheckConstraint("primary_report_id <> secondary_report_id", name="duplicate_distinct_reports"),)

    secondary_report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), primary_key=True)
    primary_report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), index=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("triage_analyses.job_id"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("staff_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
