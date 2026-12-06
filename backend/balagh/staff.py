from secrets import compare_digest, token_urlsafe
from typing import Annotated
from urllib.parse import urlencode

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, select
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
    StaffUser,
    TelegramJob,
)
from balagh.triage.presentation import triage_context
from balagh_ui import TEMPLATES_DIR

router = APIRouter(prefix="/staff")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals["report_status_labels"] = REPORT_STATUS_LABELS
password_hasher = PasswordHasher()


def get_session(request: Request):
    with request.app.state.sessions() as session:
        yield session


DatabaseSession = Annotated[Session, Depends(get_session)]


def get_reviewer(request: Request, session: DatabaseSession) -> StaffUser:
    staff_id = request.session.get("staff_id")
    if not isinstance(staff_id, int):
        raise HTTPException(status_code=401, detail="Sign in to open the staff queue.")
    staff = session.get(StaffUser, staff_id)
    if (
        staff is None
        or not staff.active
        or staff.role != "reviewer"
        or staff.municipality_id != DEMO_MUNICIPALITY
    ):
        raise HTTPException(status_code=403, detail="Reviewer access is required.")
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


def scoped_report(
    session: Session, reviewer: StaffUser, report_id: int, *, lock: bool = False
) -> Report:
    query = select(Report).where(
        Report.id == report_id, Report.municipality_id == reviewer.municipality_id
    )
    report = session.scalar(query.with_for_update() if lock else query)
    if report is None:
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
    request.session.clear()
    request.session.update(staff_id=staff.id, csrf_token=token_urlsafe(24))
    return RedirectResponse(destination, status_code=303)


@router.post("/logout")
def logout(request: Request, csrf_token: Annotated[str, Form()]):
    verify_csrf(request, csrf_token)
    request.session.clear()
    return RedirectResponse(request.url_for("staff_login").path, status_code=303)


def report_listing(reviewer: StaffUser):
    return (
        select(Report, Department.name)
        .outerjoin(
            Department,
            and_(
                Department.id == Report.department_id,
                Department.municipality_id == Report.municipality_id,
            ),
        )
        .where(Report.municipality_id == reviewer.municipality_id)
    )


@router.get("", name="staff_queue")
def staff_queue(
    request: Request,
    session: DatabaseSession,
    reviewer: PageReviewer,
    category: str | None = None,
):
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
    reports_by_category = {code: [] for code in CATEGORIES}
    for report, department in reports:
        reports_by_category[report.category].append((report, department))
    cards = [
        {
            "code": code,
            "reports": entries,
            "open_count": sum(report.status == "open" for report, _ in entries),
            "in_progress_count": sum(
                report.status == "in_progress" for report, _ in entries
            ),
        }
        for code, entries in reports_by_category.items()
        if category is None or code == category
    ]
    return templates.TemplateResponse(
        request,
        "queue.html",
        {
            "reviewer": reviewer,
            "reports": reports,
            "routed_count": sum(department is not None for _, department in reports),
            "cards": cards,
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
    ).all()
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
            "triage": triage_context(session, report),
            "priorities": PRIORITIES,
        },
    )


@router.get("/reports/{report_id}/photo", name="report_photo")
def report_photo(session: DatabaseSession, reviewer: Reviewer, report_id: int):
    jpeg = session.scalar(
        select(ReportPhoto.jpeg_bytes)
        .join(Report, Report.id == ReportPhoto.report_id)
        .where(
            Report.id == report_id, Report.municipality_id == reviewer.municipality_id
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
    report = scoped_report(session, reviewer, report_id, lock=True)
    if report.version != version:
        raise HTTPException(
            status_code=409, detail="The report changed. Reopen it before routing."
        )
    department = scoped_department(session, reviewer, department_id)
    if report.department_id != department.id:
        session.add(
            ReportEvent(
                report_id=report.id,
                actor_id=reviewer.id,
                action="routed",
                previous_department_id=report.department_id,
                new_department_id=department.id,
            )
        )
        report.department_id = department.id
        report.version += 1
        session.commit()
    return RedirectResponse(
        request.url_for("report_detail", report_id=report_id).path, status_code=303
    )
