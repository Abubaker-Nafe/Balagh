from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import or_, select

from balagh.models import (
    Report,
    TelegramDeliveryAttempt,
    TelegramDeliveryRetry,
    TelegramJob,
)
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    require_action,
    templates,
    verify_csrf,
)

router = APIRouter(prefix="/staff/notifications")


def report_notifications(municipality_id: str):
    return (
        select(TelegramJob, Report.id)
        .join(Report, Report.id == TelegramJob.report_id)
        .where(Report.municipality_id == municipality_id, TelegramJob.kind == "message")
    )


@router.get("")
def notification_queue(
    request: Request, session: DatabaseSession, reviewer: PageReviewer
):
    require_action(reviewer, "administer")
    rows = session.execute(
        report_notifications(reviewer.municipality_id)
        .where(or_(TelegramJob.state == "failed", TelegramJob.retry_from_attempt > 0))
        .order_by(TelegramJob.run_at.desc(), TelegramJob.id.desc())
        .limit(100)
    ).all()
    attempts = session.scalars(
        select(TelegramDeliveryAttempt)
        .where(TelegramDeliveryAttempt.job_id.in_([job.id for job, _ in rows]))
        .order_by(TelegramDeliveryAttempt.attempt)
    ).all()
    history = {}
    for attempt in attempts:
        history.setdefault(attempt.job_id, []).append(attempt)
    return templates.TemplateResponse(
        request,
        "notifications.html",
        {"reviewer": reviewer, "rows": rows, "history": history},
    )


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
