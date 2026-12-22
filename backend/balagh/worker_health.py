# Track Worker check-ins and compute stale heartbeats, queued work and overdue-job age for Admin monitoring.
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from balagh.knowledge_models import KnowledgeIngestionJob, KnowledgeVersion
from balagh.models import DEMO_MUNICIPALITY, Report, TelegramJob, WorkerCheckIn

CHECK_IN_INTERVAL_SECONDS = 15
CHECK_IN_LIMIT = timedelta(seconds=120)
WORKER_NAME = "queue"


def record_check_in(session: Session) -> None:
    check_in = insert(WorkerCheckIn).values(name=WORKER_NAME, checked_in_at=func.clock_timestamp())
    session.execute(check_in.on_conflict_do_update(
        index_elements=[WorkerCheckIn.name],
        set_={"checked_in_at": check_in.excluded.checked_in_at},
    ))


@dataclass(frozen=True)
class QueueHealth:
    last_check_in: datetime | None
    check_in_overdue: bool
    oldest_overdue_seconds: int | None


# Measure the current backlog and heartbeat freshness using the configured queue scope.
def queue_health(session: Session, municipality_id: str, *, knowledge_enabled: bool) -> QueueHealth:
    now = func.statement_timestamp()
    check_in = select(WorkerCheckIn.checked_in_at).where(WorkerCheckIn.name == WORKER_NAME).scalar_subquery()
    pending = and_(TelegramJob.state == "pending", TelegramJob.run_at <= now)
    expired = and_(TelegramJob.state == "sending", TelegramJob.lease_until <= now)
    scoped = [
        Report.municipality_id == municipality_id,
        and_(
            TelegramJob.kind.in_(("staff_policy", "staff_analytics", "jenin_sync")),
            TelegramJob.payload["scope"]["municipality_id"].astext == municipality_id,
        ),
    ]
    if municipality_id == DEMO_MUNICIPALITY:
        # New Telegram drafts belong to the same municipality as the bot intake.
        scoped.append(TelegramJob.kind == "transcribe")
    oldest = select(func.min(case(
        (pending, TelegramJob.run_at), else_=TelegramJob.lease_until,
    ))).select_from(TelegramJob).outerjoin(Report, Report.id == TelegramJob.report_id).where(
        or_(pending, expired), or_(*scoped),
    ).scalar_subquery()
    if knowledge_enabled:
        pending = and_(KnowledgeIngestionJob.state == "pending", KnowledgeIngestionJob.run_at <= now)
        expired = and_(KnowledgeIngestionJob.state == "running", KnowledgeIngestionJob.lease_until <= now)
        oldest_ingestion = select(func.min(case(
            (pending, KnowledgeIngestionJob.run_at), else_=KnowledgeIngestionJob.lease_until,
        ))).join(KnowledgeVersion, KnowledgeVersion.id == KnowledgeIngestionJob.version_id).where(
            or_(pending, expired), KnowledgeVersion.municipality_id == municipality_id,
        ).scalar_subquery()
        oldest = func.least(oldest, oldest_ingestion)
    observed_at, last_check_in, oldest_due_at = session.execute(select(now, check_in, oldest)).one()
    return QueueHealth(
        last_check_in=last_check_in,
        check_in_overdue=last_check_in is None or observed_at - last_check_in > CHECK_IN_LIMIT,
        oldest_overdue_seconds=int((observed_at - oldest_due_at).total_seconds()) if oldest_due_at else None,
    )
