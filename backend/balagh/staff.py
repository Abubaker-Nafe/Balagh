from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from typing import Annotated
from urllib.parse import urlencode

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from balagh.intake import CATEGORIES
from balagh.models import (
    DEMO_MUNICIPALITY,
    PRIORITIES,
    REPORT_STATUS_LABELS,
    Department,
    Report,
    ReportEvent,
    ReportPhoto,
    StaffSession,
    StaffUser,
    TelegramJob,
)
from balagh.permissions import report_scope, staff_can
from balagh.triage.presentation import triage_context
from balagh_ui import TEMPLATES_DIR

router = APIRouter(prefix="/staff")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals["report_status_labels"] = REPORT_STATUS_LABELS
templates.env.globals["staff_can"] = staff_can
password_hasher = PasswordHasher()
STAFF_SESSION_LIFETIME = timedelta(hours=8)


def get_session(request: Request):
    with request.app.state.sessions() as session:
        yield session


DatabaseSession = Annotated[Session, Depends(get_session)]


def stored_staff_session(request: Request, session: Session) -> StaffSession | None:
    token = request.session.get("staff_token")
    if not isinstance(token, str):
        return None
    return session.get(StaffSession, sha256(token.encode()).hexdigest())


def revoke_current_session(request: Request, session: Session, now: datetime) -> None:
    issued = stored_staff_session(request, session)
    if issued is not None and issued.revoked_at is None:
        issued.revoked_at = now


def get_reviewer(request: Request, session: DatabaseSession) -> StaffUser:
    issued = stored_staff_session(request, session)
    now = datetime.now(UTC)
    if issued is None or issued.revoked_at is not None or issued.expires_at <= now:
        raise HTTPException(status_code=401, detail="Sign in to open the staff queue.")
    staff = session.get(StaffUser, issued.staff_id)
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
        department = session.get(Department, staff.department_id) if staff.department_id else None
        if department is None or department.municipality_id != staff.municipality_id:
            raise HTTPException(status_code=403, detail="A municipal department is required.")
    elif staff.role != "admin" and not (
        staff.role == "reviewer" and staff.municipality_id == DEMO_MUNICIPALITY
    ):
        raise HTTPException(status_code=403, detail="Staff access is required.")
    return staff


Reviewer = Annotated[StaffUser, Depends(get_reviewer)]


def get_page_reviewer(request: Request, session: DatabaseSession) -> StaffUser:
    try:
        return get_reviewer(request, session)
    except HTTPException as error:
        if error.status_code != 401:
            raise

    destination = request.url.path
    category = request.query_params.get("category")
    if destination == request.url_for("staff_queue").path and category in CATEGORIES:
        destination += f"?category={category}"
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


def verify_csrf(request: Request, csrf_token: str) -> None:
    expected = request.session.get("csrf_token", "")
    if not expected or not compare_digest(csrf_token.encode(), expected.encode()):
        raise HTTPException(
            status_code=403, detail="Form expired. Refresh and try again."
        )


def require_action(staff: StaffUser, action: str) -> None:
    if not staff_can(staff, action):
        raise HTTPException(status_code=403, detail="This action requires a different staff role.")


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


@router.get("", name="staff_queue")
def staff_queue(
    request: Request,
    session: DatabaseSession,
    reviewer: PageReviewer,
    category: str | None = None,
):
    scoped_queue = reviewer.role in ("head", "employee")
    if scoped_queue:
        category = None
    if category is not None and category not in CATEGORIES:
        raise HTTPException(status_code=422, detail="Choose a report category.")
    query = (
        report_listing(reviewer)
        .where(Report.status != "closed")
        .order_by(
            Report.department_id.is_not(None),
            Report.created_at.desc(),
            Report.id.desc(),
        )
    )
    if category is not None:
        query = query.where(Report.category == category)
    reports = session.execute(query).all()
    if scoped_queue:
        department = session.get_one(Department, reviewer.department_id)
        groups = [(department.code, department.name, reports)]
    else:
        reports_by_category = {code: [] for code in CATEGORIES}
        for report, department_name in reports:
            reports_by_category[report.category].append((report, department_name))
        groups = [
            (code, code.capitalize(), entries)
            for code, entries in reports_by_category.items()
            if category is None or code == category
        ]
    cards = [
        {
            "code": code,
            "title": title,
            "reports": entries,
            "open_count": sum(report.status == "open" for report, _ in entries),
            "in_progress_count": sum(
                report.status == "in_progress" for report, _ in entries
            ),
        }
        for code, title, entries in groups
    ]
    return templates.TemplateResponse(
        request,
        "queue.html",
        {
            "reviewer": reviewer,
            "reports": reports,
            "routed_count": sum(
                report.department_id is not None and department is not None
                for report, department in reports
            ),
            "cards": cards,
            "scoped_queue": scoped_queue,
            "categories": CATEGORIES,
            "category": category,
        },
    )


@router.get("/reports/{report_id}", name="report_detail")
def report_detail(
    request: Request, session: DatabaseSession, reviewer: PageReviewer, report_id: int
):
    report = scoped_report(session, reviewer, report_id)
    departments = session.scalars(
        select(Department)
        .where(Department.municipality_id == reviewer.municipality_id)
        .order_by(Department.name)
    ).all()
    history = session.execute(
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
    ).all() if staff_can(reviewer, "audit") else []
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
    photo = session.execute(
        select(
            ReportPhoto.jpeg_bytes.is_not(None).label("stored"),
            ReportPhoto.observation,
            TelegramJob.state.label("status"),
        )
        .join(TelegramJob, TelegramJob.report_id == ReportPhoto.report_id)
        .where(ReportPhoto.report_id == report.id, TelegramJob.kind == "observe_photo")
    ).one_or_none()
    return templates.TemplateResponse(
        request,
        "report.html",
        {
            "reviewer": reviewer,
            "report": report,
            "departments": departments,
            "department_names": {
                department.id: department.name for department in departments
            },
            "history": history,
            "receipt": receipt,
            "photo": photo,
            "triage": triage_context(session, report, reviewer),
            "assignees": assignees,
            "priorities": PRIORITIES,
        },
    )


@router.get("/reports/{report_id}/photo", name="report_photo")
def report_photo(session: DatabaseSession, reviewer: Reviewer, report_id: int):
    jpeg = session.scalar(
        select(ReportPhoto.jpeg_bytes)
        .join(Report, Report.id == ReportPhoto.report_id)
        .where(
            Report.id == report_id, report_scope(reviewer)
        )
    )
    if jpeg is None:
        raise HTTPException(status_code=404, detail="Photo not available.")
    return Response(
        jpeg, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff"}
    )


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
):
    verify_csrf(request, csrf_token)
    require_action(reviewer, "assign")
    report = scoped_report(session, reviewer, report_id, lock=True)
    if report.version != version or report.status == "closed" or report.department_id is None:
        raise HTTPException(status_code=409, detail="Refresh and confirm an open report's department.")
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
    if report.assignee_id != employee.id:
        session.add(ReportEvent(
            report_id=report.id, actor_id=reviewer.id, action="assigned",
            previous_assignee_id=report.assignee_id, new_assignee_id=employee.id,
            reason=reason.strip(),
        ))
        report.assignee_id = employee.id
        report.version += 1
        session.commit()
    return RedirectResponse(
        request.url_for("report_detail", report_id=report_id).path, status_code=303
    )
