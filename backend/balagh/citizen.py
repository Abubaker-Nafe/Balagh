# Citizen website routes validate a single-use sign-in grant, enforce report ownership and expose citizen-safe history.
from datetime import UTC, datetime, timedelta
from secrets import compare_digest, token_urlsafe
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from balagh.models import (
    DEMO_MUNICIPALITY,
    CitizenAccount,
    CitizenFeedback,
    CitizenWebSession,
    Report,
    ReportEvent,
    WebsiteLoginToken,
)
from balagh.report_map import map_payload, map_pins
from balagh.report_provenance import report_input_provenance
from balagh.report_workflow import (
    PUBLIC_STATUS,
    pending_information,
    pending_reopen_request,
    request_reopening,
)
from balagh.staff import DatabaseSession, templates
from balagh.website_links import CITIZEN_COOKIE, find_citizen_session, token_hash

router = APIRouter()
COOKIE = CITIZEN_COOKIE
SESSION_LIFETIME = timedelta(hours=8)
PUBLIC_REASON_EVENTS = {
    "info_requested", "info_provided", "location_requested", "resolution_submitted",
    "reopen_requested", "reopen_declined",
}
PUBLIC_EVENT_LABELS = {
    "location_requested": "طُلب توضيح الموقع",
    "reopen_requested": "أُرسل طلب إعادة الفتح",
    "reopen_declined": "رُفض طلب إعادة الفتح",
}


class WebsiteExchange(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def require_website(request: Request, *, write: bool = False) -> None:
    links = request.app.state.website_links
    if links is None:
        raise HTTPException(status_code=503, detail="Citizen website is unavailable.")
    origin = f"{request.url.scheme}://{request.url.netloc.casefold()}"
    if origin != links.origin or (write and request.headers.get("origin") != links.origin):
        raise HTTPException(status_code=403, detail="Use the secure website link from Telegram.")


# Resolve the current token-backed session before granting access to a private citizen page.
def citizen_session(request: Request, session: DatabaseSession) -> CitizenWebSession | None:
    return find_citizen_session(session, request.cookies.get(COOKIE, ""), datetime.now(UTC))


# Authenticate state-changing citizen requests and validate the submitted CSRF token.
def citizen_write(request: Request, session: DatabaseSession, csrf_token: str) -> CitizenWebSession:
    require_website(request, write=True)
    viewer = citizen_session(request, session)
    if viewer is None:
        raise HTTPException(status_code=401, detail="Use a new sign-in link from Telegram.")
    citizen = session.get_one(CitizenAccount, viewer.citizen_id, with_for_update=True)
    if citizen.blocked or not compare_digest(csrf_token.encode(), viewer.csrf_token.encode()):
        raise HTTPException(status_code=403, detail="Invalid citizen session or form.")
    return viewer


# Apply citizen identity and municipal scope to every report-list query.
def owned_reports(viewer: CitizenWebSession):
    return select(Report).where(
        Report.municipality_id == DEMO_MUNICIPALITY, Report.citizen_id == viewer.citizen_id,
    )


# Return an individual report only when it belongs to the authenticated citizen.
def owned_report(session: DatabaseSession, viewer: CitizenWebSession, report_id: int, *, lock=False):
    query = owned_reports(viewer).where(Report.id == report_id)
    report = session.scalar(query.with_for_update() if lock else query)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    return report


def can_give_feedback(report: Report) -> bool:
    return report.status == "resolved" or (report.status == "closed" and report.closure_type == "verified")


@router.get("/citizen")
def open_citizen_website(request: Request):
    require_website(request)
    return templates.TemplateResponse(request, "citizen_entry.html")


# Exchange a valid, short-lived, single-use grant for a website session.
@router.post("/api/v1/auth/website-exchange")
def exchange_website_token(request: Request, session: DatabaseSession, form: WebsiteExchange):
    require_website(request, write=True)
    hashed = token_hash(form.token)
    grant = session.get(WebsiteLoginToken, hashed)
    now = datetime.now(UTC)
    if grant is None or grant.used_at is not None or grant.expires_at <= now:
        raise HTTPException(status_code=409, detail="Use a new sign-in link from Telegram.")
    citizen = session.get_one(CitizenAccount, grant.citizen_id, with_for_update=True)
    if citizen.blocked:
        raise HTTPException(status_code=409, detail="Use a new sign-in link from Telegram.")
    consumed = session.scalar(
        update(WebsiteLoginToken)
        .where(
            WebsiteLoginToken.token_hash == hashed,
            WebsiteLoginToken.used_at.is_(None),
            WebsiteLoginToken.expires_at > datetime.now(UTC),
        )
        .values(used_at=now)
        .returning(WebsiteLoginToken.citizen_id)
    )
    if consumed is None:
        raise HTTPException(status_code=409, detail="Use a new sign-in link from Telegram.")
    credential = token_urlsafe(32)
    previous = citizen_session(request, session)
    if previous is not None:
        previous.revoked_at = now
    session.add(CitizenWebSession(
        token_hash=token_hash(credential), citizen_id=consumed,
        csrf_token=token_urlsafe(32), expires_at=now + SESSION_LIFETIME,
    ))
    session.commit()
    response = Response(status_code=204)
    response.set_cookie(COOKIE, credential, max_age=int(SESSION_LIFETIME.total_seconds()),
                        secure=True, httponly=True, samesite="lax", path="/")
    return response


@router.get("/citizen/reports")
def citizen_reports(request: Request, session: DatabaseSession, before: Annotated[int | None, Query(gt=0)] = None):
    require_website(request)
    viewer = citizen_session(request, session)
    if viewer is None:
        return RedirectResponse("/citizen", status_code=303)
    query = owned_reports(viewer).order_by(Report.id.desc()).limit(26)
    if before is not None:
        query = query.where(Report.id < before)
    reports = list(session.scalars(query))
    return templates.TemplateResponse(request, "citizen_reports.html", {
        "viewer": viewer, "reports": reports[:25], "status_labels": PUBLIC_STATUS,
        "next_before": reports[24].id if len(reports) > 25 else None,
    })


# Build a citizen-safe report view with public timeline, requested information and feedback controls.
@router.get("/citizen/reports/{report_id}")
def citizen_report(request: Request, session: DatabaseSession, report_id: int):
    require_website(request)
    viewer = citizen_session(request, session)
    if viewer is None:
        return RedirectResponse("/citizen", status_code=303)
    report = owned_report(session, viewer, report_id)
    events = session.scalars(select(ReportEvent).where(
        ReportEvent.report_id == report.id,
        (ReportEvent.new_status.is_not(None) | ReportEvent.action.in_(PUBLIC_EVENT_LABELS)),
    ).order_by(ReportEvent.id.desc()))
    timeline = [{
        "label": PUBLIC_EVENT_LABELS.get(event.action, PUBLIC_STATUS.get(event.new_status)),
        "created_at": event.created_at,
        "message": event.reason
        if event.action in PUBLIC_REASON_EVENTS or event.new_status == "rejected" else None,
    } for event in events]
    reopened = pending_reopen_request(session, report)
    question = pending_information(session, report.id) if report.status == "needs_information" else None
    return templates.TemplateResponse(request, "citizen_report.html", {
        "viewer": viewer, "report": report, "status_labels": PUBLIC_STATUS,
        "input_provenance": report_input_provenance(session, report),
        "timeline": timeline, "question": question.reason if question else None,
        "feedback": session.get(CitizenFeedback, report.id), "can_feedback": can_give_feedback(report),
        "can_reopen": report.pilot_workflow and report.status == "resolved" and reopened is None,
        "reopen_pending": reopened is not None,
    })


@router.get("/citizen/map")
def citizen_map(request: Request, session: DatabaseSession):
    require_website(request)
    viewer = citizen_session(request, session)
    if viewer is None:
        return RedirectResponse("/citizen", status_code=303)
    pins, more = map_pins(session, (owned_reports(viewer).whereclause,))
    return templates.TemplateResponse(request, "citizen_map.html", {
        "viewer": viewer, "pins": pins[:25], "more": more,
        "map": map_payload(pins, [], request.app.state.map_tiles, citizen=True),
    })


# Validate eligibility and ownership before recording a rating.
@router.post("/citizen/reports/{report_id}/feedback")
def submit_feedback(
    request: Request, session: DatabaseSession, report_id: int,
    rating: Annotated[int, Form(ge=1, le=5)],
    csrf_token: Annotated[str, Form(max_length=64)],
    comment: Annotated[str, Form(max_length=500)] = "",
):
    viewer = citizen_write(request, session, csrf_token)
    report = owned_report(session, viewer, report_id, lock=True)
    if not can_give_feedback(report) or session.get(CitizenFeedback, report.id):
        raise HTTPException(status_code=409, detail="Feedback is unavailable for this report.")
    if "\x00" in comment:
        raise HTTPException(status_code=422, detail="Enter a valid comment.")
    session.add(CitizenFeedback(
        report_id=report.id, citizen_id=viewer.citizen_id, rating=rating, comment=comment.strip() or None,
    ))
    session.commit()
    return RedirectResponse(f"/citizen/reports/{report.id}", status_code=303)


# Route the owner's reopening request through the normal report workflow.
@router.post("/citizen/reports/{report_id}/reopen")
def citizen_reopen(
    request: Request, session: DatabaseSession, report_id: int,
    reason: Annotated[str, Form(max_length=250)], csrf_token: Annotated[str, Form(max_length=64)],
):
    viewer = citizen_write(request, session, csrf_token)
    report = owned_report(session, viewer, report_id, lock=True)
    reason = reason.strip()
    if not reason or "\x00" in reason:
        raise HTTPException(status_code=422, detail="Enter a valid reason.")
    if not request_reopening(session, report, viewer.citizen_id, reason, datetime.now(UTC)):
        raise HTTPException(status_code=409, detail="Reopening is unavailable for this report.")
    session.commit()
    return RedirectResponse(f"/citizen/reports/{report.id}", status_code=303)


@router.post("/citizen/logout")
def citizen_logout(
    request: Request, session: DatabaseSession, csrf_token: Annotated[str, Form(max_length=64)],
):
    viewer = citizen_write(request, session, csrf_token)
    viewer.revoked_at = datetime.now(UTC)
    session.commit()
    response = RedirectResponse("/citizen", status_code=303)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax", path="/")
    return response
