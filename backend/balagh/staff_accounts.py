# Admin routes for municipal departments, category mappings, accounts and citizen access management.
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from balagh.db import municipal_categories
from balagh.intake import lock_chat
from balagh.models import (
    DEMO_MUNICIPALITY,
    CitizenAccount,
    CitizenWebSession,
    Department,
    MunicipalAudit,
    Municipality,
    ReportCategory,
    StaffSession,
    StaffUser,
    WebsiteLoginToken,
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


class CategoryForm(BaseModel):
    csrf_token: str
    category_id: int = Field(default=0, ge=0)
    code: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,19}$")
    name: str = Field(min_length=1, max_length=100)
    arabic_name: str = Field(min_length=1, max_length=60)
    active: bool = False
    department_id: int = Field(ge=0)
    review_hours: int = Field(ge=1, le=8760)
    resolution_hours: int = Field(ge=1, le=8760)
    resolution_evidence_required: bool = False


# Require Administrator permission and CSRF validation for municipal configuration changes.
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


@router.get("/categories")
def categories(request: Request, session: DatabaseSession, reviewer: PageReviewer):
    require_action(reviewer, "administer")
    departments = session.scalars(
        select(Department)
        .where(Department.municipality_id == reviewer.municipality_id)
        .order_by(Department.name)
    ).all()
    return templates.TemplateResponse(
        request,
        "categories.html",
        {
            "reviewer": reviewer,
            "categories": municipal_categories(session, reviewer.municipality_id),
            "departments": departments,
        },
    )


# Validate targets and department mapping, preserve stable category identity and audit changes.
@router.post("/categories")
def save_category(
    request: Request, session: DatabaseSession, reviewer: Reviewer,
    form: Annotated[CategoryForm, Form()],
):
    admin_change(request, session, reviewer, form.csrf_token)
    name, arabic_name = form.name.strip(), form.arabic_name.strip()
    if not name or not arabic_name or "\x00" in name + arabic_name:
        raise HTTPException(status_code=422, detail="Enter both category names.")
    if form.department_id:
        scoped_department(session, reviewer, form.department_id)
    after = {
        "code": form.code,
        "name": name,
        "arabic_name": arabic_name,
        "active": form.active,
        "department_id": form.department_id or None,
        "review_hours": form.review_hours,
        "resolution_hours": form.resolution_hours,
        "resolution_evidence_required": form.resolution_evidence_required,
    }
    if form.category_id:
        category = session.get(ReportCategory, form.category_id)
        if category is None or category.municipality_id != reviewer.municipality_id:
            raise HTTPException(status_code=404, detail="Category not found.")
        if category.code != form.code:
            raise HTTPException(status_code=422, detail="The category code is permanent.")
        before = {field: getattr(category, field) for field in after}
        for field, value in after.items():
            setattr(category, field, value)
        category_id = category.id
    else:
        before = {}
        category_id = session.scalar(
            insert(ReportCategory)
            .values(municipality_id=reviewer.municipality_id, **after)
            .on_conflict_do_nothing(index_elements=["municipality_id", "code"])
            .returning(ReportCategory.id)
        )
        if category_id is None:
            raise HTTPException(status_code=409, detail="That category code already exists.")
    if before != after:
        session.add(MunicipalAudit(
            municipality_id=reviewer.municipality_id,
            actor_id=reviewer.id,
            action="category_updated" if before else "category_created",
            subject_id=category_id,
            before=before,
            after=after,
        ))
    session.commit()
    return RedirectResponse("/staff/categories", status_code=303)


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


# Create a scoped staff account with role, department and hashed password.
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


# Update an eligible account and revoke access when its authority changes.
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


# Apply the authorized block/unblock operation and record its municipal audit.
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
    session.refresh(citizen, with_for_update=True)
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
        if blocked:
            now = datetime.now(UTC)
            session.execute(
                update(CitizenWebSession).where(
                    CitizenWebSession.citizen_id == user_id, CitizenWebSession.revoked_at.is_(None)
                ).values(revoked_at=now)
            )
            session.execute(
                update(WebsiteLoginToken).where(
                    WebsiteLoginToken.citizen_id == user_id, WebsiteLoginToken.used_at.is_(None)
                ).values(used_at=now)
            )
    session.commit()
    return RedirectResponse("/staff/citizens", status_code=303)
