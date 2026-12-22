# Core staff authentication, scoped report queues and detail views, with official routing and assignment operations.
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from typing import Annotated
from urllib.parse import urlencode

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from balagh.db import find_category, municipal_categories
from balagh.media_progress import (
    media_attempts,
    photo_observation_job,
    transcription_jobs,
)
from balagh.models import (
    DEMO_MUNICIPALITY,
    DEMO_STATUS_LABELS,
    PRIORITIES,
    REPORT_STATUS_LABELS,
    Department,
    Draft,
    MunicipalAudit,
    Municipality,
    Report,
    ReportEvent,
    ReportPhoto,
    ResolutionPhoto,
    StaffSession,
    StaffUser,
    TelegramJob,
)
from balagh.municipal_ai import municipal_ai_features
from balagh.permissions import report_scope, staff_can
from balagh.report_provenance import report_input_provenance
from balagh.report_workflow import (
    REVIEWERS,
    WORK_STATUSES,
    can_correct_closure,
    pending_information,
    pending_reopen_request,
    pending_work_question,
    pilot_transition_allowed,
    transition_options,
)
from balagh.staff_media import private_jpeg, require_media_signature, signed_media_path
from balagh.triage.presentation import critical_escalation_ids, triage_context
from balagh.website_links import CITIZEN_COOKIE, find_citizen_session
from balagh_ui import TEMPLATES_DIR

router = APIRouter(prefix="/staff")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals["report_status_labels"] = REPORT_STATUS_LABELS
templates.env.globals["demo_status_labels"] = DEMO_STATUS_LABELS
templates.env.globals["staff_can"] = staff_can
password_hasher = PasswordHasher()
STAFF_SESSION_LIFETIME = timedelta(hours=8)
QUEUE_PAGE_SIZE = 25


def get_session(request: Request):
    with request.app.state.sessions() as session:
        yield session


DatabaseSession = Annotated[Session, Depends(get_session)]


def staff_token_hash(request: Request) -> str | None:
    token = request.session.get("staff_token")
    return sha256(token.encode()).hexdigest() if isinstance(token, str) else None


def revoke_current_session(request: Request, session: Session, now: datetime) -> None:
    token_hash = staff_token_hash(request)
    issued = session.get(StaffSession, token_hash) if token_hash is not None else None
    if issued is not None and issued.revoked_at is None:
        issued.revoked_at = now


# Resolve the server-side session to an active staff account for protected API routes.
def get_reviewer(request: Request, session: DatabaseSession) -> StaffUser:
    token_hash = staff_token_hash(request)
    record = None
    if token_hash is not None:
        record = session.execute(
            select(StaffSession, StaffUser, Department.municipality_id, Municipality.name)
            .outerjoin(StaffUser, StaffUser.id == StaffSession.staff_id)
            .outerjoin(Department, Department.id == StaffUser.department_id)
            .outerjoin(Municipality, Municipality.id == StaffUser.municipality_id)
            .where(StaffSession.token_hash == token_hash)
        ).one_or_none()
    issued, staff, department_municipality, municipality_name = record if record is not None else (None, None, None, None)
    now = datetime.now(UTC)
    if issued is None or issued.revoked_at is not None or issued.expires_at <= now:
        links = request.app.state.website_links
        origin = f"{request.url.scheme}://{request.url.netloc.casefold()}"
        if links is not None and origin == links.origin and find_citizen_session(
            session, request.cookies.get(CITIZEN_COOKIE, ""), now,
        ) is not None:
            raise HTTPException(status_code=403, detail="Staff access is required.")
        raise HTTPException(status_code=401, detail="Sign in to open the staff queue.")
    if staff is None:
        raise HTTPException(status_code=403, detail="Staff access is required.")
    if not staff.active:
        session.execute(
            update(StaffSession)
            .where(StaffSession.staff_id == staff.id, StaffSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        session.commit()
        raise HTTPException(status_code=403, detail="Staff access is required.")
    if staff.role in ("employee", "head"):
        if department_municipality != staff.municipality_id:
            raise HTTPException(status_code=403, detail="A municipal department is required.")
    elif staff.role != "admin" and not (
        staff.role == "reviewer" and staff.municipality_id == DEMO_MUNICIPALITY
    ):
        raise HTTPException(status_code=403, detail="Staff access is required.")
    if request.app.state.knowledge_base_enabled and staff_can(staff, "search_knowledge"):
        features = municipal_ai_features(session, staff.municipality_id, request.app.state.municipal_ai_settings_enabled)
        if features.staff_policy_search:
            # Bind browser conversation metadata to this sign-in and current scope.
            scope = f"{token_hash}:{staff.id}:{staff.municipality_id}:{staff.role}:{staff.department_id}"
            request.state.policy_assistant_context = sha256(scope.encode()).hexdigest()
            request.state.policy_assistant_municipality = municipality_name
    return staff


Reviewer = Annotated[StaffUser, Depends(get_reviewer)]


# Resolve the session for browser pages and redirect unauthenticated visitors to sign-in.
def get_page_reviewer(request: Request, session: DatabaseSession) -> StaffUser:
    try:
        return get_reviewer(request, session)
    except HTTPException as error:
        if error.status_code != 401:
            raise

    destination = request.url.path
    if destination == request.url_for("staff_queue").path:
        query = urlencode({
            key: value for key, value in request.query_params.items()
            if key in ("category", "waiting", "verification") and value
        })
        if query:
            destination += f"?{query}"
    elif destination == request.url_for("staff_history").path:
        filters = urlencode(
            [
                (key, value)
                for key, value in request.query_params.items()
                if key in ("category", "description", "date_from", "date_to")
                and 0 < len(value) <= 250
            ]
        )
        if filters:
            destination += f"?{filters}"
    request.session["staff_return_to"] = destination
    raise HTTPException(
        status_code=303, headers={"Location": request.url_for("staff_login").path}
    )


PageReviewer = Annotated[StaffUser, Depends(get_page_reviewer)]


# Compare the submitted token with the current session before any staff mutation.
def verify_csrf(request: Request, csrf_token: str) -> None:
    expected = request.session.get("csrf_token", "")
    if not expected or not compare_digest(csrf_token.encode(), expected.encode()):
        raise HTTPException(
            status_code=403, detail="Form expired. Refresh and try again."
        )


def require_action(staff: StaffUser, action: str) -> None:
    if not staff_can(staff, action):
        raise HTTPException(status_code=403, detail="This action requires a different staff role.")


# Load a report only through the caller's authorized municipality and assignment scope.
def scoped_report(
    session: Session, reviewer: StaffUser, report_id: int, *, lock: bool = False
) -> Report:
    query = select(Report).where(Report.id == report_id, report_scope(reviewer))
    report = session.scalar(query.with_for_update() if lock else query)
    if report is None:
        if lock and session.scalar(select(Report.id).where(
            Report.id == report_id, Report.municipality_id == reviewer.municipality_id
        )) is not None:
            raise HTTPException(status_code=403, detail="This report is outside your staff scope.")
        raise HTTPException(status_code=404, detail="Report not found.")
    return report


def scoped_department(
    session: Session, reviewer: StaffUser, department_id: int
) -> Department:
    department = session.scalar(
        select(Department).where(
            Department.id == department_id,
            Department.municipality_id == reviewer.municipality_id,
        )
    )
    if department is None:
        raise HTTPException(
            status_code=422, detail="Choose a department in this municipality."
        )
    return department


def password_matches(staff: StaffUser, password: str) -> bool:
    try:
        return password_hasher.verify(staff.password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


@router.get("/login", name="staff_login")
def login_page(request: Request):
    if "csrf_token" not in request.session:
        request.session["csrf_token"] = token_urlsafe(24)
    return templates.TemplateResponse(request, "login.html")


# Validate configured credentials and issue a server-side session cookie.
@router.post("/login")
def login(
    request: Request,
    session: DatabaseSession,
    username: Annotated[str, Form(min_length=1, max_length=80)],
    password: Annotated[str, Form(min_length=1, max_length=256)],
    csrf_token: Annotated[str, Form()],
):
    verify_csrf(request, csrf_token)
    staff = session.scalar(
        select(StaffUser).where(StaffUser.username == username.strip().casefold())
    )
    if staff is None or not staff.active or not password_matches(staff, password):
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "The username or password was incorrect."},
            status_code=401,
        )
    destination = request.session.get(
        "staff_return_to", request.url_for("staff_queue").path
    )
    now = datetime.now(UTC)
    revoke_current_session(request, session, now)
    token = token_urlsafe(32)
    session.add(
        StaffSession(
            staff_id=staff.id,
            token_hash=sha256(token.encode()).hexdigest(),
            expires_at=now + STAFF_SESSION_LIFETIME,
        )
    )
    session.commit()
    request.session.clear()
    request.session.update(staff_token=token, csrf_token=token_urlsafe(24))
    return RedirectResponse(destination, status_code=303)


@router.post("/logout")
def logout(request: Request, session: DatabaseSession, csrf_token: Annotated[str, Form()]):
    verify_csrf(request, csrf_token)
    revoke_current_session(request, session, datetime.now(UTC))
    session.commit()
    request.session.clear()
    return RedirectResponse(request.url_for("staff_login").path, status_code=303)


# Build report visibility, category and pagination data shared by queue views.
def report_listing(reviewer: StaffUser):
    return (
        select(Report, Department.name)
        .outerjoin(
            Department,
            and_(
                Department.id
                == func.coalesce(Report.department_id, Report.provisional_department_id),
                Department.municipality_id == Report.municipality_id,
            ),
        )
        .where(report_scope(reviewer))
    )


def queue_page_url(category: str | None, page: int, *, waiting: bool, verification: bool) -> str:
    parameters = {"page": page}
    if category is not None:
        parameters["category"] = category
    if waiting:
        parameters["waiting"] = "true"
    if verification:
        parameters["verification"] = "true"
    return "/staff?" + urlencode(parameters)


# Render permitted categories, status filters and counts from the scoped report collection.
@router.get("", name="staff_queue")
def staff_queue(
    request: Request,
    session: DatabaseSession,
    reviewer: PageReviewer,
    category: str | None = None,
    waiting: bool = False,
    verification: bool = False,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
):
    can_verify = staff_can(reviewer, "verify_resolution")
    if verification:
        require_action(reviewer, "verify_resolution")
    if waiting and verification:
        raise HTTPException(status_code=422, detail="Choose one queue view.")
    scoped_queue = reviewer.role in ("head", "employee")
    catalog = municipal_categories(session, reviewer.municipality_id)
    names = {entry.code: entry.name for entry in catalog}
    if scoped_queue:
        category = None
    if verification:
        status_filter = Report.status == "resolved"
    elif waiting:
        status_filter = Report.status == "needs_information"
    else:
        status_filter = Report.status.not_in(("closed", "rejected", "needs_information"))
    official_department = select(Department.id).where(
        Department.id == Report.department_id,
        Department.municipality_id == Report.municipality_id,
    ).exists()
    totals = {
        row.category: row for row in session.execute(
            select(
                Report.category, func.count().label("total"),
                func.count().filter(Report.status == "in_progress").label("in_progress"),
                func.count().filter(official_department).label("routed"),
            )
            .where(report_scope(reviewer), status_filter)
            .group_by(Report.category)
            .order_by(Report.category)
        )
    }
    if category is not None and category not in names and category not in totals:
        raise HTTPException(status_code=422, detail="Choose a report category.")
    selected_totals = [row for code, row in totals.items() if category is None or code == category]
    total_count = sum(row.total for row in selected_totals)
    routed_count = sum(row.routed for row in selected_totals)
    order = (Report.department_id.is_not(None), Report.created_at.desc(), Report.id.desc())
    query = report_listing(reviewer).where(status_filter).order_by(*order)
    single_card = scoped_queue or category is not None
    if single_card:
        last_page = max(1, (total_count + QUEUE_PAGE_SIZE - 1) // QUEUE_PAGE_SIZE)
        page = min(page, last_page)
        if category is not None:
            query = query.where(Report.category == category)
        query = query.offset((page - 1) * QUEUE_PAGE_SIZE).limit(QUEUE_PAGE_SIZE)
    else:
        ranked = (
            select(Report.id, func.row_number().over(partition_by=Report.category, order_by=order).label("position"))
            .where(report_scope(reviewer), status_filter).subquery()
        )
        query = query.join(ranked, ranked.c.id == Report.id).where(ranked.c.position <= QUEUE_PAGE_SIZE)
        page = last_page = 1
    reports = session.execute(query).all()
    categories = dict.fromkeys(
        [entry.code for entry in catalog if entry.active] + list(totals)
    )
    if category is not None:
        categories.setdefault(category)
    if scoped_queue:
        department = session.get_one(Department, reviewer.department_id)
        groups = [(department.code, department.name, reports, total_count, sum(row.in_progress for row in selected_totals))]
    else:
        reports_by_category = {code: [] for code in categories}
        for report, department_name in reports:
            reports_by_category.setdefault(report.category, []).append((report, department_name))
            categories.setdefault(report.category)
        groups = [
            (code, names.get(code, code.capitalize()), entries,
             totals[code].total if code in totals else 0, totals[code].in_progress if code in totals else 0)
            for code, entries in reports_by_category.items()
            if category is None or code == category
        ]
    cards = [
        {"code": code, "title": title, "reports": entries, "open_count": count - in_progress,
         "in_progress_count": in_progress, "truncated": not single_card and count > len(entries)}
        for code, title, entries, count, in_progress in groups
    ]
    return templates.TemplateResponse(
        request,
        "queue.html",
        {
            "reviewer": reviewer,
            "total_count": total_count,
            "routed_count": routed_count,
            "cards": cards,
            "scoped_queue": scoped_queue,
            "waiting": waiting,
            "verification": verification,
            "can_verify": can_verify,
            "head_queue_entries": [report for report, _ in reports if pilot_transition_allowed(report, "under_review", None)]
            if reviewer.role == "head" and not (waiting or verification) else [],
            "queue_view": "verification=true" if verification else "waiting=true" if waiting else "",
            "page": page, "last_page": last_page,
            "previous_page": queue_page_url(category, page - 1, waiting=waiting, verification=verification) if page > 1 else "",
            "next_page": queue_page_url(category, page + 1, waiting=waiting, verification=verification) if page < last_page else "",
            "has_waiting": waiting or session.scalar(select(Report.id).where(
                report_scope(reviewer), Report.status == "needs_information"
            ).limit(1)) is not None,
            "now": datetime.now(UTC),
            "critical_reports": critical_escalation_ids(session, [report for report, _ in reports])
            if staff_can(reviewer, "confirm_critical") else set(),
            "categories": {
                code: names.get(code, code.capitalize())
                for code in categories
            } if not scoped_queue else {},
            "category": category,
        },
    )


# Collect authorized report fields, evidence, analyses, workflow controls and audit history.
@router.get("/reports/{report_id}", name="report_detail")
def report_detail(
    request: Request, session: DatabaseSession, reviewer: PageReviewer, report_id: int
):
    report = scoped_report(session, reviewer, report_id)
    category_entry = find_category(session, report.municipality_id, report.category)
    submitted_category = None
    if report.pilot_workflow:
        code = session.scalar(select(Draft.category).where(
            Draft.id == report.draft_id, Draft.chat_id == report.citizen_id, Draft.state == "submitted",
        ))
        if code and code != report.category:
            original = find_category(session, report.municipality_id, code)
            submitted_category = original.name if original else code.capitalize()
    reopen_request = pending_reopen_request(session, report)
    now = datetime.now(UTC)
    work_question = pending_work_question(session, report, now, request.app.state.information_wait)
    departments = session.scalars(
        select(Department)
        .where(Department.municipality_id == reviewer.municipality_id)
        .order_by(Department.name)
    ).all()
    event_query = (
        select(ReportEvent, StaffUser.username)
        .outerjoin(
            StaffUser,
            and_(
                StaffUser.id == ReportEvent.actor_id,
                StaffUser.municipality_id == report.municipality_id,
            ),
        )
        .where(ReportEvent.report_id == report.id)
        .order_by(ReportEvent.created_at, ReportEvent.id)
    )
    history = session.execute(event_query).all() if staff_can(reviewer, "audit") else []
    show_notes = report.pilot_workflow and staff_can(reviewer, "internal_note")
    internal_notes = session.execute(
        event_query.where(ReportEvent.action == "internal_note")
    ).all() if show_notes else []
    work_messages = session.execute(
        event_query.where(ReportEvent.action.in_(("work_question_asked", "work_question_answered")))
        .order_by(None).order_by(ReportEvent.id.desc()).limit(20)
    ).all() if show_notes else []
    resolution_rows = session.execute(
        select(ReportEvent, ResolutionPhoto.kind)
        .outerjoin(ResolutionPhoto, ResolutionPhoto.event_id == ReportEvent.id)
        .where(ReportEvent.report_id == report.id, ReportEvent.action == "resolution_submitted")
        .order_by(ReportEvent.id.desc(), ResolutionPhoto.kind.desc())
    ).all() if report.pilot_workflow else []
    resolutions = {}
    for event, kind in resolution_rows:
        evidence = resolutions.setdefault(event, [])
        if kind:
            path = request.url_for(
                "resolution_photo", report_id=report.id, event_id=event.id, kind=kind,
            ).path
            evidence.append((kind, signed_media_path(
                request, path, reviewer.id, report.id, f"resolution:{event.id}:{kind}",
            )))
    assignees = session.scalars(
        select(StaffUser)
        .where(
            StaffUser.municipality_id == report.municipality_id,
            StaffUser.department_id == report.department_id,
            StaffUser.role == "employee",
            StaffUser.active.is_(True),
        )
        .order_by(StaffUser.username)
    ).all() if report.department_id and staff_can(reviewer, "assign") else []
    receipt = session.scalar(
        select(TelegramJob.state).where(TelegramJob.event_key == f"receipt:{report.id}")
    )
    information_request = pending_information(session, report.id) if report.status == "needs_information" else None
    information_delivery = None
    if information_request is not None:
        if information_request.action == "location_requested":
            information_delivery = receipt
        else:
            information_delivery = session.scalar(select(TelegramJob.state).where(
                TelegramJob.event_key == f"status:{information_request.id}"
            ))
    photos = session.execute(
        select(
            ReportPhoto.position,
            ReportPhoto.jpeg_bytes.is_not(None).label("stored"),
            ReportPhoto.observation,
            TelegramJob.state.label("status"),
            TelegramJob.attempts,
            TelegramJob.payload.label("job_payload"),
        )
        .outerjoin(TelegramJob, photo_observation_job())
        .where(ReportPhoto.report_id == report.id)
        .order_by(ReportPhoto.position)
    ).all()
    media_jobs = [
        ("Voice transcription", job.state, job.attempts, media_attempts(job.payload))
        for job in transcription_jobs(session, report)
    ]
    photo_attempts = {}
    for photo in photos:
        if photo.status is not None:
            attempts = media_attempts(photo.job_payload)
            photo_attempts[photo.position] = attempts
            media_jobs.append((f"Photo {photo.position}", photo.status, photo.attempts, attempts))
    photo_paths = {}
    for photo in photos:
        if not photo.stored:
            continue
        if photo.position == 1:
            path = request.url_for("report_photo", report_id=report.id).path
        else:
            path = request.url_for(
                "report_photo_at", report_id=report.id, position=photo.position
            ).path
        photo_paths[photo.position] = (
            signed_media_path(request, path, reviewer.id, report.id, f"photo:{photo.position}")
            if report.pilot_workflow else path
        )
    workflow_conflict = request.session.get("workflow_conflict_report") == report.id
    if workflow_conflict:
        request.session.pop("workflow_conflict_report")
    return templates.TemplateResponse(
        request,
        "report.html",
        {
            "reviewer": reviewer,
            "report": report,
            "workflow_conflict": workflow_conflict,
            "input_provenance": report_input_provenance(session, report),
            "category_name": category_entry.name if category_entry else report.category.capitalize(),
            "submitted_category": submitted_category,
            "workflow_options": transition_options(
                report, reviewer.role, has_reopen_request=reopen_request is not None,
                closure_correctable=reviewer.role in REVIEWERS and can_correct_closure(session, report),
            ),
            "reopen_request": reopen_request,
            "resolutions": resolutions,
            "resolution_evidence_required": bool(category_entry and category_entry.resolution_evidence_required),
            "show_notes": show_notes,
            "internal_notes": internal_notes,
            "information_request": information_request,
            "information_delivery": information_delivery,
            "work_messages": work_messages,
            "work_question": work_question,
            "can_ask_work_question": show_notes and reviewer.role == "employee" and report.status in WORK_STATUSES,
            "now": now,
            "departments": departments,
            "department_names": {
                department.id: department.name for department in departments
            },
            "history": history,
            "receipt": receipt,
            "photos": photos,
            "photo_paths": photo_paths,
            "photo_attempts": photo_attempts,
            "media_jobs": media_jobs,
            "triage": triage_context(session, report, reviewer),
            "assignees": assignees,
            "priorities": PRIORITIES,
        },
    )


@router.get("/reports/{report_id}/photo/{position}", name="report_photo_at")
@router.get("/reports/{report_id}/photo", name="report_photo")
def report_photo(
    request: Request, session: DatabaseSession, reviewer: Reviewer, report_id: int,
    position: int = 1, signature: Annotated[str, Query(max_length=512)] = "",
):
    report = scoped_report(session, reviewer, report_id)
    if not 1 <= position <= 3:
        raise HTTPException(status_code=404, detail="Photo not available.")
    if report.pilot_workflow:
        require_media_signature(request, signature, reviewer.id, report_id, f"photo:{position}")
    jpeg = session.scalar(
        select(ReportPhoto.jpeg_bytes)
        .where(ReportPhoto.report_id == report_id, ReportPhoto.position == position)
    )
    if jpeg is None:
        raise HTTPException(status_code=404, detail="Photo not available.")
    return private_jpeg(jpeg)


# Validate a staff routing change and record its official department decision.
@router.post("/reports/{report_id}/route")
def route_report(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    department_id: Annotated[int, Form(gt=0)],
    version: Annotated[int, Form(gt=0)],
    csrf_token: Annotated[str, Form()],
):
    verify_csrf(request, csrf_token)
    require_action(reviewer, "route")
    report = scoped_report(session, reviewer, report_id, lock=True)
    if report.version != version:
        raise HTTPException(
            status_code=409, detail="The report changed. Reopen it before routing."
        )
    if report.pilot_workflow and report.status not in ("submitted", "under_review"):
        raise HTTPException(status_code=409, detail="Routing changes require a report under review.")
    department = scoped_department(session, reviewer, department_id)
    if reviewer.role == "head" and department.id != reviewer.department_id:
        raise HTTPException(status_code=403, detail="Choose your own department.")
    if report.department_id != department.id:
        session.add(
            ReportEvent(
                report_id=report.id,
                actor_id=reviewer.id,
                action="routed",
                previous_department_id=report.department_id,
                new_department_id=department.id,
                previous_assignee_id=report.assignee_id,
            )
        )
        report.department_id = department.id
        report.assignee_id = None
        report.version += 1
        session.commit()
    return RedirectResponse(
        request.url_for("report_detail", report_id=report_id).path, status_code=303
    )


# Require an eligible employee in the responsible department and audit the assignment.
@router.post("/reports/{report_id}/assign")
def assign_report(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    assignee_id: Annotated[int, Form(gt=0)],
    version: Annotated[int, Form(gt=0)],
    reason: Annotated[str, Form(min_length=1, max_length=250)],
    csrf_token: Annotated[str, Form()],
    reset_target: Annotated[bool, Form()] = False,
):
    verify_csrf(request, csrf_token)
    try:
        require_action(reviewer, "assign")
    except HTTPException:
        # Record the attempted reference without looking it up or storing the form contents.
        session.add(MunicipalAudit(
            municipality_id=reviewer.municipality_id, actor_id=reviewer.id,
            action="report_assignment_denied",
            subject_id=report_id if 0 < report_id < 2**63 else 0,
            before={}, after={},
        ))
        session.commit()
        raise
    report = scoped_report(session, reviewer, report_id, lock=True)
    if report.version != version or report.status == "closed" or report.department_id is None:
        raise HTTPException(status_code=409, detail="Refresh and confirm an open report's department.")
    if report.pilot_workflow and report.status != "accepted":
        raise HTTPException(status_code=409, detail="Accept the report before assigning work.")
    employee = session.scalar(
        select(StaffUser).where(
            StaffUser.id == assignee_id,
            StaffUser.municipality_id == report.municipality_id,
            StaffUser.department_id == report.department_id,
            StaffUser.role == "employee",
            StaffUser.active.is_(True),
        ).with_for_update(read=True)
    )
    if employee is None or not reason.strip():
        raise HTTPException(status_code=422, detail="Choose an active department employee and give a reason.")
    if reset_target and (
        not report.pilot_workflow or report.assignee_id is None or report.assignee_id == employee.id
    ):
        raise HTTPException(status_code=422, detail="Reset the target only when reassigning pilot work.")
    if report.assignee_id != employee.id:
        session.add(ReportEvent(
            report_id=report.id, actor_id=reviewer.id, action="assigned",
            previous_assignee_id=report.assignee_id, new_assignee_id=employee.id,
            reason=reason.strip(),
        ))
        report.assignee_id = employee.id
        report.version += 1
        if reset_target:
            previous_due = report.resolution_due_at
            report.resolution_due_at = datetime.now(UTC) + timedelta(hours=report.resolution_target_hours)
            session.add(ReportEvent(
                report_id=report.id, actor_id=reviewer.id, action="resolution_target_reset",
                reason=f"{reason.strip()} ({previous_due.isoformat()} → {report.resolution_due_at.isoformat()})",
            ))
        session.commit()
    return RedirectResponse(
        request.url_for("report_detail", report_id=report_id).path, status_code=303
    )
