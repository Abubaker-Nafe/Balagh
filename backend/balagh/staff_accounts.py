from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from balagh.intake import lock_chat
from balagh.models import (
    DEMO_MUNICIPALITY,
    CitizenAccount,
    Department,
    MunicipalAudit,
    Municipality,
    StaffSession,
    StaffUser,
)
from balagh.permissions import STAFF_ROLES
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    password_hasher,
    require_action,
    scoped_department,
    templates,
    verify_csrf,
)

router = APIRouter(prefix="/staff")
StaffRole = Literal["employee", "head", "admin"]


def admin_change(
    request: Request, session: DatabaseSession, reviewer: Reviewer, csrf_token: str
):
    verify_csrf(request, csrf_token)
    session.get_one(Municipality, reviewer.municipality_id, with_for_update=True)
    session.refresh(reviewer)
    require_action(reviewer, "administer")
    if not reviewer.active:
        raise HTTPException(status_code=403, detail="Staff access is required.")


def department_for_staff(session, reviewer, role, department_id):
    if role == "admin":
        return None
    if not department_id:
        raise HTTPException(status_code=422, detail="Choose a municipal department.")
    return scoped_department(session, reviewer, department_id).id


def account_state(staff: StaffUser) -> dict:
    return {
        "role": staff.role,
        "department_id": staff.department_id,
        "active": staff.active,
    }


@router.get("/departments")
def departments(request: Request, session: DatabaseSession, reviewer: PageReviewer):
    require_action(reviewer, "administer")
    entries = session.scalars(
        select(Department)
        .where(Department.municipality_id == reviewer.municipality_id)
        .order_by(Department.name)
    ).all()
    return templates.TemplateResponse(
        request, "departments.html", {"reviewer": reviewer, "entries": entries}
    )


@router.post("/departments")
def create_department(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    code: Annotated[str, Form(pattern=r"^[a-z][a-z0-9_-]{0,31}$")],
    name: Annotated[str, Form(min_length=1, max_length=100)],
    csrf_token: Annotated[str, Form()],
):
    admin_change(request, session, reviewer, csrf_token)
    name = name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Enter a department name.")
    department_id = session.scalar(
        insert(Department)
        .values(code=code, name=name, municipality_id=reviewer.municipality_id)
        .on_conflict_do_nothing(index_elements=["municipality_id", "code"])
        .returning(Department.id)
    )
    if department_id is None:
        raise HTTPException(
            status_code=409, detail="That department code already exists."
        )
    session.add(
        MunicipalAudit(
            municipality_id=reviewer.municipality_id,
            actor_id=reviewer.id,
            action="department_created",
            subject_id=department_id,
            before={},
            after={"code": code, "name": name},
        )
    )
    session.commit()
    return RedirectResponse("/staff/departments", status_code=303)


@router.post("/departments/{department_id}")
def rename_department(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    department_id: int,
    name: Annotated[str, Form(min_length=1, max_length=100)],
    csrf_token: Annotated[str, Form()],
):
    admin_change(request, session, reviewer, csrf_token)
    department = scoped_department(session, reviewer, department_id)
    name = name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Enter a department name.")
    if department.name != name:
        session.add(
            MunicipalAudit(
                municipality_id=reviewer.municipality_id,
                actor_id=reviewer.id,
                action="department_renamed",
                subject_id=department_id,
                before={"name": department.name},
                after={"name": name},
            )
        )
        department.name = name
    session.commit()
    return RedirectResponse("/staff/departments", status_code=303)


@router.get("/accounts")
def accounts(request: Request, session: DatabaseSession, reviewer: PageReviewer):
    require_action(reviewer, "administer")
    users = session.scalars(
        select(StaffUser)
        .where(StaffUser.municipality_id == reviewer.municipality_id)
        .order_by(StaffUser.username)
    ).all()
    departments = session.scalars(
        select(Department)
        .where(Department.municipality_id == reviewer.municipality_id)
        .order_by(Department.name)
    ).all()
    return templates.TemplateResponse(
        request,
        "accounts.html",
        {
            "reviewer": reviewer,
            "users": users,
            "departments": departments,
            "roles": STAFF_ROLES,
        },
    )


@router.post("/accounts")
def create_staff(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    username: Annotated[str, Form(min_length=1, max_length=80)],
    password: Annotated[str, Form(min_length=12, max_length=256)],
    role: Annotated[StaffRole, Form()],
    csrf_token: Annotated[str, Form()],
    department_id: Annotated[int | None, Form(gt=0)] = None,
):
    admin_change(request, session, reviewer, csrf_token)
    username = username.strip().casefold()
    if not 0 < len(username) <= 80:
        raise HTTPException(status_code=422, detail="Enter a valid username.")
    state = {
        "role": role,
        "department_id": department_for_staff(session, reviewer, role, department_id),
        "active": True,
    }
    staff_id = session.scalar(
        insert(StaffUser)
        .values(
            username=username,
            password_hash=password_hasher.hash(password),
            municipality_id=reviewer.municipality_id,
            **state,
        )
        .on_conflict_do_nothing(index_elements=["username"])
        .returning(StaffUser.id)
    )
    if staff_id is None:
        raise HTTPException(status_code=409, detail="This username is unavailable.")
    session.add(
        MunicipalAudit(
            municipality_id=reviewer.municipality_id,
            actor_id=reviewer.id,
            action="staff_created",
            subject_id=staff_id,
            before={},
            after=state,
        )
    )
    session.commit()
    return RedirectResponse("/staff/accounts", status_code=303)


@router.post("/accounts/{staff_id}")
def change_staff(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    staff_id: int,
    role: Annotated[StaffRole, Form()],
    active: Annotated[bool, Form()],
    csrf_token: Annotated[str, Form()],
    department_id: Annotated[int | None, Form(gt=0)] = None,
):
    admin_change(request, session, reviewer, csrf_token)
    target = session.get(StaffUser, staff_id, with_for_update=True)
    if target is None or target.municipality_id != reviewer.municipality_id:
        raise HTTPException(status_code=404, detail="Staff account not found.")
    if target.id == reviewer.id or target.role == "reviewer":
        raise HTTPException(
            status_code=403, detail="Choose another pilot staff account."
        )
    before = account_state(target)
    target.role = role
    target.department_id = department_for_staff(session, reviewer, role, department_id)
    target.active = active
    after = account_state(target)
    if before != after:
        session.execute(
            update(StaffSession)
            .where(
                StaffSession.staff_id == target.id, StaffSession.revoked_at.is_(None)
            )
            .values(revoked_at=datetime.now(UTC))
        )
        session.add(
            MunicipalAudit(
                municipality_id=reviewer.municipality_id,
                actor_id=reviewer.id,
                action="staff_changed",
                subject_id=target.id,
                before=before,
                after=after,
            )
        )
    session.commit()
    return RedirectResponse("/staff/accounts", status_code=303)


@router.get("/citizens")
def citizens(request: Request, session: DatabaseSession, reviewer: PageReviewer):
    require_action(reviewer, "administer")
    if reviewer.municipality_id != DEMO_MUNICIPALITY:
        raise HTTPException(status_code=404, detail="Citizen intake is unavailable.")
    accounts = session.scalars(
        select(CitizenAccount)
        .order_by(CitizenAccount.telegram_user_id.desc())
        .limit(100)
    ).all()
    return templates.TemplateResponse(
        request, "citizens.html", {"reviewer": reviewer, "accounts": accounts}
    )


@router.post("/citizens/{user_id}/access")
def change_citizen_access(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    user_id: int,
    blocked: Annotated[bool, Form()],
    csrf_token: Annotated[str, Form()],
):
    admin_change(request, session, reviewer, csrf_token)
    citizen = session.get(CitizenAccount, user_id)
    if reviewer.municipality_id != DEMO_MUNICIPALITY or citizen is None:
        raise HTTPException(status_code=404, detail="Citizen account not found.")
    lock_chat(session, user_id)
    session.refresh(citizen)
    if citizen.blocked != blocked:
        session.add(
            MunicipalAudit(
                municipality_id=reviewer.municipality_id,
                actor_id=reviewer.id,
                action="citizen_access_changed",
                subject_id=user_id,
                before={"blocked": citizen.blocked},
                after={"blocked": blocked},
            )
        )
        citizen.blocked = blocked
    session.commit()
    return RedirectResponse("/staff/citizens", status_code=303)
