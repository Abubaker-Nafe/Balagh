from datetime import UTC, date, datetime, time
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from balagh.intake import CATEGORIES, PUBLIC_STATUS, queue_message
from balagh.models import CitizenAccount, Draft, Report, ReportEvent, ReportStatus
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    report_listing,
    require_action,
    scoped_report,
    templates,
    verify_csrf,
)

router = APIRouter(prefix="/staff")


@router.get("/history", name="staff_history")
def staff_history(
    request: Request,
    session: DatabaseSession,
    reviewer: PageReviewer,
    date_from: Annotated[str, Query(max_length=10)] = "",
    date_to: Annotated[str, Query(max_length=10)] = "",
    category: Annotated[str, Query(max_length=16)] = "",
    description: Annotated[str, Query(max_length=250)] = "",
):
    description = description.strip()
    query = report_listing(reviewer).where(Report.status == "closed")
    error = None
    try:
        start = date.fromisoformat(date_from) if date_from else None
        end = date.fromisoformat(date_to) if date_to else None
    except ValueError:
        error = "Enter valid dates in YYYY-MM-DD format."
    else:
        if start and end and start > end:
            error = "The end date must be on or after the start date."
        if start:
            query = query.where(
                Report.closed_at >= datetime.combine(start, time.min, UTC)
            )
        if end:
            query = query.where(
                Report.closed_at <= datetime.combine(end, time.max, UTC)
            )

    if category:
        if category not in CATEGORIES:
            error = "Choose Roads, Water, or all categories."
        query = query.where(Report.category == category)
    if description:
        query = query.where(Report.description.icontains(description, autoescape=True))
    reports = (
        []
        if error
        else session.execute(
            query.order_by(Report.closed_at.desc(), Report.id.desc())
        ).all()
    )
    return templates.TemplateResponse(
        request,
        "history.html",
        {
            "reviewer": reviewer,
            "reports": reports,
            "categories": CATEGORIES,
            "category": category,
            "date_from": date_from,
            "date_to": date_to,
            "description": description,
            "filtered": bool(date_from or date_to or category or description),
            "error": error,
        },
        status_code=422 if error else 200,
    )


@router.post("/reports/{report_id}/status")
def change_report_status(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    status: Annotated[ReportStatus, Form()],
    status_version: Annotated[int, Form(gt=0)],
    csrf_token: Annotated[str, Form()],
):
    verify_csrf(request, csrf_token)
    report = scoped_report(session, reviewer, report_id, lock=True)
    if "closed" in (status, report.status):
        require_action(reviewer, "close")
    if report.status_version != status_version:
        raise HTTPException(
            status_code=409,
            detail="The status changed. Refresh the report and try again.",
        )
    if report.status != status:
        now = datetime.now(UTC)
        event = ReportEvent(
                report_id=report.id,
                actor_id=reviewer.id,
                action="status_changed",
                previous_status=report.status,
                new_status=status,
                created_at=now,
        )
        session.add(event)
        if "closed" in (report.status, status):
            # A decision prepared before closure cannot be applied after reopening.
            report.version += 1
        report.status = status
        report.status_version += 1
        report.closed_at = now if status == "closed" else None
        recipient = session.scalar(
            select(CitizenAccount.telegram_user_id)
            .join(Draft, Draft.chat_id == CitizenAccount.telegram_user_id)
            .where(Draft.id == report.draft_id, CitizenAccount.blocked.is_(False))
        )
        if recipient is not None:
            session.flush()
            queue_message(
                session, recipient, f"status:{event.id}",
                f"تحديث البلاغ {report.reference}: {PUBLIC_STATUS[status]}.",
                report_id=report.id,
            )
        session.commit()
    return RedirectResponse(
        request.url_for("report_detail", report_id=report_id).path, status_code=303
    )
