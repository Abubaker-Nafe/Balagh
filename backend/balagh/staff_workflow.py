# Staff report status, work-question, resolution evidence and internal-note endpoints for the pilot lifecycle.
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from balagh.db import find_category, municipal_categories
from balagh.jobs import JobError, queue_message
from balagh.media import validated_photo
from balagh.models import (
    CitizenAccount,
    DemoStatus,
    Draft,
    Report,
    ReportEvent,
    ResolutionPhoto,
)
from balagh.permissions import report_scope
from balagh.report_workflow import (
    PUBLIC_STATUS,
    STAFF_TRANSITIONS,
    ask_work_question,
    can_correct_closure,
    pending_reopen_request,
    pilot_transition_allowed,
    queue_citizen_notice,
    record_transition,
    transition_options,
)
from balagh.staff import (
    QUEUE_PAGE_SIZE,
    DatabaseSession,
    PageReviewer,
    Reviewer,
    queue_page_url,
    report_listing,
    require_action,
    scoped_department,
    scoped_report,
    templates,
    verify_csrf,
)
from balagh.staff_media import private_jpeg, require_media_signature

router = APIRouter(prefix="/staff")


# Start review on eligible submitted reports from the Head's currently scoped queue.
@router.post("/queue/enter")
def enter_head_queue(
    request: Request, session: DatabaseSession, reviewer: Reviewer,
    csrf_token: Annotated[str, Form()],
    entries: Annotated[list[str], Form(min_length=1, max_length=QUEUE_PAGE_SIZE)],
    page: Annotated[int, Form(ge=1, le=100_000)] = 1,
):
    verify_csrf(request, csrf_token)
    if reviewer.role != "head":
        raise HTTPException(status_code=403, detail="A department Head must open this queue.")
    versions = {}
    for entry in entries:
        match = re.fullmatch(r"([1-9][0-9]{0,17}):([1-9][0-9]{0,9})", entry)
        if match is None:
            raise HTTPException(status_code=422, detail="Refresh the department queue.")
        versions[int(match[1])] = int(match[2])
    reports = session.scalars(
        select(Report).where(
            report_scope(reviewer), Report.id.in_(versions), Report.status == "submitted", Report.pilot_workflow.is_(True),
        ).order_by(Report.id).with_for_update()
    ).all()
    now = datetime.now(UTC)
    for report in reports:
        if report.status_version == versions[report.id] and pilot_transition_allowed(report, "under_review", None):
            record_transition(session, report, "under_review", now, reason="Entered the active department Head queue.")
    session.commit()
    return RedirectResponse(queue_page_url(None, page, waiting=False, verification=False), status_code=303)


# Validate uploaded repair evidence before storing a resolution attempt.
def resolution_photo_bytes(upload: UploadFile, max_bytes: int) -> bytes:
    content = upload.file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail="The evidence photo exceeds the size limit.")
    try:
        return validated_photo(content, max_bytes=max_bytes, pilot=True)
    except JobError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/reports/{report_id}/resolution-photos/{event_id}/{kind}", name="resolution_photo")
def resolution_photo(
    request: Request, session: DatabaseSession, reviewer: Reviewer,
    report_id: int, event_id: int, kind: str, signature: Annotated[str, Query(max_length=512)] = "",
):
    scoped_report(session, reviewer, report_id)
    if kind not in ("before", "after"):
        raise HTTPException(status_code=404, detail="Evidence photo not available.")
    require_media_signature(request, signature, reviewer.id, report_id, f"resolution:{event_id}:{kind}")
    photo = session.scalar(
        select(ResolutionPhoto.jpeg_bytes)
        .join(ReportEvent, ReportEvent.id == ResolutionPhoto.event_id)
        .where(
            ReportEvent.report_id == report_id, ReportEvent.action == "resolution_submitted",
            ResolutionPhoto.event_id == event_id, ResolutionPhoto.kind == kind,
        )
    )
    if photo is None:
        raise HTTPException(status_code=404, detail="Evidence photo not available.")
    return private_jpeg(photo)


@router.get("/history", name="staff_history")
def staff_history(
    request: Request,
    session: DatabaseSession,
    reviewer: PageReviewer,
    date_from: Annotated[str, Query(max_length=10)] = "",
    date_to: Annotated[str, Query(max_length=10)] = "",
    category: Annotated[str, Query(max_length=20)] = "",
    description: Annotated[str, Query(max_length=250)] = "",
):
    description = description.strip()
    categories = {
        entry.code: entry.name
        for entry in municipal_categories(session, reviewer.municipality_id)
    }
    ended_at = func.coalesce(Report.closed_at, Report.status_changed_at)
    query = report_listing(reviewer).where(Report.status.in_(("closed", "rejected")))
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
                ended_at >= datetime.combine(start, time.min, UTC)
            )
        if end:
            query = query.where(
                ended_at <= datetime.combine(end, time.max, UTC)
            )

    if category:
        if category not in categories:
            error = "Choose a report category."
        query = query.where(Report.category == category)
    if description:
        query = query.where(Report.description.icontains(description, autoescape=True))
    reports = (
        []
        if error
        else session.execute(
            query.order_by(ended_at.desc(), Report.id.desc())
        ).all()
    )
    return templates.TemplateResponse(
        request,
        "history.html",
        {
            "reviewer": reviewer,
            "reports": reports,
            "categories": categories,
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
    status: Annotated[DemoStatus, Form()],
    status_version: Annotated[int, Form(gt=0)],
    csrf_token: Annotated[str, Form()],
):
    verify_csrf(request, csrf_token)
    report = scoped_report(session, reviewer, report_id, lock=True)
    if report.pilot_workflow:
        raise HTTPException(status_code=409, detail="Use an available pilot workflow action.")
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
        report.status_changed_at = now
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


# A bookmarked or refreshed action URL should return to the authorized report.
@router.get("/reports/{report_id}/workflow")
def workflow_page(request: Request, session: DatabaseSession, reviewer: PageReviewer, report_id: int):
    report = scoped_report(session, reviewer, report_id)
    return RedirectResponse(request.url_for("report_detail", report_id=report.id).path, status_code=303)


# Validate the selected workflow transition, version, required reason and evidence before recording it.
@router.post("/reports/{report_id}/workflow")
def change_pilot_status(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    action: Annotated[str, Form(max_length=32)],
    version: Annotated[int, Form(gt=0)],
    status_version: Annotated[int, Form(gt=0)],
    csrf_token: Annotated[str, Form()],
    reason: Annotated[str, Form(max_length=250)] = "",
    department_id: Annotated[int | None, Form(gt=0)] = None,
    before_photo: Annotated[UploadFile | None, File()] = None,
    after_photo: Annotated[UploadFile | None, File()] = None,
):
    verify_csrf(request, csrf_token)
    report = scoped_report(session, reviewer, report_id, lock=True)
    rule = STAFF_TRANSITIONS.get(action)
    if rule is None:
        raise HTTPException(status_code=422, detail="Choose a report action.")
    if reviewer.role not in rule.roles:
        raise HTTPException(status_code=403, detail="This action requires a different staff role.")
    reopen_request = pending_reopen_request(session, report)
    if (
        report.version != version or report.status_version != status_version
        or action not in transition_options(
            report, reviewer.role, has_reopen_request=reopen_request is not None,
            closure_correctable=action == "reopen_closed" and can_correct_closure(session, report),
        )
    ):
        # Browser forms return to the freshly loaded report with a one-time warning.
        # Programmatic clients keep the conflict response for optimistic concurrency.
        if "text/html" in request.headers.get("accept", "").lower():
            request.session["workflow_conflict_report"] = report.id
            return RedirectResponse(request.url_for("report_detail", report_id=report.id).path, status_code=303)
        raise HTTPException(status_code=409, detail="This action is unavailable. Refresh the report.")
    reason = reason.strip()
    if rule.reason_label and (not reason or "\x00" in reason):
        raise HTTPException(status_code=422, detail="Enter a valid question or reason.")

    now = datetime.now(UTC)
    photos = {}
    if action == "resolve":
        category = find_category(session, report.municipality_id, report.category, lock=True)
        if category and category.resolution_evidence_required and not (before_photo and after_photo):
            raise HTTPException(status_code=422, detail="Attach both a before and an after photo.")
        photos = {
            kind: resolution_photo_bytes(upload, request.app.state.pilot_image_max_bytes)
            for kind, upload in (("before", before_photo), ("after", after_photo))
            if upload is not None
        }
    elif before_photo or after_photo:
        raise HTTPException(status_code=422, detail="Attach evidence when marking work resolved.")
    if rule.department_required:
        if department_id is None:
            raise HTTPException(status_code=422, detail="Choose a responsible department.")
        department = scoped_department(session, reviewer, department_id)
        if reviewer.role == "head" and department.id != reviewer.department_id:
            raise HTTPException(status_code=403, detail="Choose your own department.")
        if report.department_id != department.id:
            session.add(ReportEvent(
                report_id=report.id, actor_id=reviewer.id, action="routed",
                previous_department_id=report.department_id, new_department_id=department.id,
                reason="Department recorded during acceptance.", created_at=now,
            ))
            report.department_id = department.id
        report.resolution_due_at = now + timedelta(hours=report.resolution_target_hours)
    if action == "request_information":
        report.information_due_at = now + request.app.state.information_wait
    if action == "reject":
        report.review_due_at = None
        report.resolution_due_at = None
    if action == "verify_resolution":
        resolved_at = session.scalar(select(ReportEvent.created_at).where(
            ReportEvent.report_id == report.id, ReportEvent.action == "resolution_submitted",
        ).order_by(ReportEvent.id.desc()).limit(1))
        if resolved_at is None:
            raise HTTPException(status_code=409, detail="The resolution submission is missing.")
        report.repaired_at = resolved_at
    elif action == "reopen_closed":
        report.repaired_at = None
    if action == "decline_reopen":
        report.version += 1
        event = ReportEvent(
            report_id=report.id, actor_id=reviewer.id, action="reopen_declined",
            reason=reason, created_at=now,
        )
        session.add(event)
        session.flush()
        queue_citizen_notice(
            session, report, f"reopen-declined:{event.id}",
            f"لم يُقبل طلب إعادة فتح البلاغ {report.reference}.\nالسبب: {reason}",
        )
    else:
        event = record_transition(
            session, report, rule.target, now, actor_id=reviewer.id,
            action={
                "request_information": "info_requested",
                "resolve": "resolution_submitted",
                "approve_reopen": "reopen_approved",
            }.get(action, "status_changed"),
            reason=reason if rule.reason_label else None,
            closure_type=rule.closure_type,
        )
        session.add_all([
            ResolutionPhoto(event_id=event.id, kind=kind, jpeg_bytes=content)
            for kind, content in photos.items()
        ])
    session.commit()
    return RedirectResponse(request.url_for("report_detail", report_id=report.id).path, status_code=303)


# Accept a work question only from the authorized assigned employee.
@router.post("/reports/{report_id}/work-question")
def send_work_question(
    request: Request, session: DatabaseSession, reviewer: Reviewer, report_id: int,
    csrf_token: Annotated[str, Form()], version: Annotated[int, Form(gt=0)],
    question: Annotated[str, Form(max_length=250)],
):
    verify_csrf(request, csrf_token)
    if reviewer.role != "employee":
        raise HTTPException(status_code=403, detail="The assigned Employee can ask a work question.")
    report = scoped_report(session, reviewer, report_id, lock=True)
    if report.version != version:
        raise HTTPException(status_code=409, detail="The report changed. Refresh before asking.")
    question = question.strip()
    if not question or "\x00" in question:
        raise HTTPException(status_code=422, detail="Enter a valid question.")
    ask_work_question(session, report, reviewer, question, datetime.now(UTC), request.app.state.information_wait)
    session.commit()
    return RedirectResponse(request.url_for("report_detail", report_id=report.id).path, status_code=303)


# Store a staff-only note using the existing report scope and audit mechanism.
@router.post("/reports/{report_id}/notes")
def add_internal_note(
    request: Request, session: DatabaseSession, reviewer: Reviewer, report_id: int,
    note: Annotated[str, Form(max_length=1000)], csrf_token: Annotated[str, Form()],
):
    verify_csrf(request, csrf_token)
    report = scoped_report(session, reviewer, report_id)
    if not report.pilot_workflow:
        raise HTTPException(status_code=403, detail="This report does not allow staff notes.")
    require_action(reviewer, "internal_note")
    note = note.strip()
    if not note or "\x00" in note:
        raise HTTPException(status_code=422, detail="Enter a valid note.")
    session.add(ReportEvent(report_id=report.id, actor_id=reviewer.id, action="internal_note", reason=note))
    session.commit()
    return RedirectResponse(request.url_for("report_detail", report_id=report.id).path, status_code=303)
