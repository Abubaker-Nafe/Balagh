# Administrator notification recovery views, delivery history and controlled failed-job retries.
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import and_, func, or_, select

from balagh.models import (
    Report,
    ReportEvent,
    TelegramDeliveryAttempt,
    TelegramDeliveryRetry,
    TelegramJob,
)
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    require_action,
    scoped_report,
    templates,
    verify_csrf,
)
from balagh.worker_health import queue_health

router = APIRouter(prefix="/staff/notifications")

NOTICE_LABELS = {
    "info_requested": "Request for information",
    "info_provided": "Citizen reply acknowledgement",
    "work_question_asked": "Work question",
    "work_question_answered": "Work reply acknowledgement",
    "duplicate_confirmed": "Duplicate closure",
    "resolution_submitted": "Resolution submitted",
    "reopen_declined": "Reopening decision",
}


def report_notifications(municipality_id: str):
    return (
        select(TelegramJob, Report.id)
        .join(Report, Report.id == TelegramJob.report_id)
        .where(Report.municipality_id == municipality_id, TelegramJob.kind == "message")
    )


# Summarize queue state and show authorized recent delivery outcomes.
@router.get("")
def notification_queue(
    request: Request,
    session: DatabaseSession,
    reviewer: PageReviewer,
    view: Literal["all", "recovery"] = "all",
    report_id: Annotated[int | None, Query(gt=0)] = None,
):
    require_action(reviewer, "administer")
    notices = report_notifications(reviewer.municipality_id)
    if report_id is not None:
        scoped_report(session, reviewer, report_id)
        notices = notices.where(Report.id == report_id)
    recent_attempt = select(TelegramDeliveryAttempt.job_id).where(
        TelegramDeliveryAttempt.job_id == TelegramJob.id,
        TelegramDeliveryAttempt.recorded_at >= datetime.now(UTC) - timedelta(days=7),
    ).exists()
    delivery_counts = dict(session.execute(
        notices.with_only_columns(TelegramJob.state, func.count())
        .where(or_(TelegramJob.state.in_(("pending", "sending")), recent_attempt))
        .group_by(TelegramJob.state)
    ).all())
    sent = delivery_counts.get("sent", 0)
    completed = sent + delivery_counts.get("failed", 0)
    query = (
        notices
        .add_columns(ReportEvent.action)
        .outerjoin(
            ReportEvent,
            and_(
                ReportEvent.report_id == Report.id,
                func.concat("status:", ReportEvent.id) == TelegramJob.event_key,
            ),
        )
    )
    if view == "recovery":
        query = query.where(
            or_(TelegramJob.state == "failed", TelegramJob.retry_from_attempt > 0)
        )
    entries = session.execute(query.order_by(TelegramJob.id.desc()).limit(100)).all()
    rows = [
        (
            job,
            related_id,
            NOTICE_LABELS.get(action)
            or (
                "Submission receipt"
                if job.event_key.startswith("receipt:")
                else "Report update"
            ),
        )
        for job, related_id, action in entries
    ]
    attempts = session.scalars(
        select(TelegramDeliveryAttempt)
        .where(TelegramDeliveryAttempt.job_id.in_([job.id for job, _, _ in rows]))
        .order_by(TelegramDeliveryAttempt.attempt)
    ).all()
    history = {}
    for attempt in attempts:
        history.setdefault(attempt.job_id, []).append(attempt)
    health = None
    if request.app.state.worker_health_enabled:
        health = queue_health(
            session, reviewer.municipality_id, knowledge_enabled=request.app.state.knowledge_base_enabled,
        )
    return templates.TemplateResponse(
        request,
        "notifications.html",
        {
            "reviewer": reviewer,
            "rows": rows,
            "history": history,
            "delivery_counts": delivery_counts,
            "completed": completed,
            "acceptance_rate": f"{sent / completed:.1%}" if completed else None,
            "view": view,
            "report_id": report_id,
            "queue_health": health,
        },
    )


# Require a failed, eligible delivery and grant a new retry budget without erasing past attempts.
@router.post("/{job_id}/retry")
def retry_notification(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    job_id: int,
    attempts: Annotated[int, Form(ge=0)],
    csrf_token: Annotated[str, Form()],
):
    verify_csrf(request, csrf_token)
    require_action(reviewer, "administer")
    job = session.scalar(
        report_notifications(reviewer.municipality_id)
        .where(TelegramJob.id == job_id)
        .with_for_update(of=TelegramJob)
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if job.state != "failed" or job.attempts != attempts:
        raise HTTPException(status_code=409, detail="Refresh the notification queue.")
    session.add(
        TelegramDeliveryRetry(
            job_id=job.id,
            attempts_before=job.attempts,
            actor_id=reviewer.id,
        )
    )
    job.retry_from_attempt = job.attempts
    job.state = "pending"
    job.run_at = datetime.now(UTC)
    session.commit()
    return RedirectResponse("/staff/notifications", status_code=303)
