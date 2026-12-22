# Browser and API endpoints for authorized analytics tool requests, queued execution and structured results.
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import Field
from sqlalchemy import select

from balagh.analytics import MAX_QUESTION_LENGTH, ToolName
from balagh.analytics_agent import (
    AnalyticsOutcome,
    audit_analytics,
    denied_analytics,
    evaluate_analytics,
)
from balagh.analytics_db import AnalyticsUnavailable
from balagh.db import municipal_categories
from balagh.management import ReportFilters
from balagh.models import Department
from balagh.permissions import staff_can
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    require_action,
    templates,
    verify_csrf,
)
from balagh.staff_agent_jobs import queue_staff_agent, staff_agent_run

router = APIRouter(prefix="/staff")
api_router = APIRouter(prefix="/api/v1/staff/analytics")
FilterQuery = Annotated[ReportFilters, Query()]


class AnalyticsRequest(ReportFilters):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    csrf_token: str = Field(max_length=128)

    def report_filters(self) -> ReportFilters:
        return ReportFilters.model_validate(self.model_dump(exclude={"question", "csrf_token"}))


# Enforce analytics permission before accepting the question or filters.
def require_analytics_request(session: DatabaseSession, reviewer: Reviewer, question: str) -> None:
    if not staff_can(reviewer, "view_workload"):
        outcome = AnalyticsOutcome(status="denied", message="Analytics requires a Head or Administrator.")
        audit_analytics(session, reviewer.municipality_id, reviewer.id, question, outcome)
        session.commit()
        raise HTTPException(status_code=403, detail=outcome.message)


def analytics_outcome(
    request: Request, session: DatabaseSession, reviewer: Reviewer, question: str, filters: ReportFilters, *,
    tool: ToolName | None = None,
) -> AnalyticsOutcome:
    require_analytics_request(session, reviewer, question)
    try:
        outcome = evaluate_analytics(
            request.app.state.analytics_reader, reviewer, question, filters, datetime.now(UTC), tool=tool,
        )
    except AnalyticsUnavailable as error:
        outcome = AnalyticsOutcome(status="unavailable", message=str(error))
    except HTTPException as error:
        audit_analytics(session, reviewer.municipality_id, reviewer.id, question, denied_analytics(error))
        session.commit()
        raise
    audit_analytics(session, reviewer.municipality_id, reviewer.id, question, outcome)
    session.commit()
    return outcome


def analytics_page(request, session, reviewer, *, form=None, outcome=None, status_code=200, job=None):
    categories = municipal_categories(session, reviewer.municipality_id)
    departments = []
    if reviewer.role == "admin":
        departments = session.scalars(select(Department).where(
            Department.municipality_id == reviewer.municipality_id,
        ).order_by(Department.name)).all()
    form = form or ReportFilters()
    return templates.TemplateResponse(request, "analytics.html", {
        "reviewer": reviewer, "form": form, "outcome": outcome, "job": job,
        "categories": categories, "departments": departments,
        "available": request.app.state.analytics_reader is not None,
    }, status_code=status_code)


@router.get("/analytics")
def analytics_home(request: Request, session: DatabaseSession, reviewer: PageReviewer):
    require_action(reviewer, "view_workload")
    return analytics_page(request, session, reviewer)


@router.post("/analytics")
def analytics_form(
    request: Request, session: DatabaseSession, reviewer: PageReviewer,
    form: Annotated[AnalyticsRequest, Form()],
):
    verify_csrf(request, form.csrf_token)
    if request.app.state.staff_agent_jobs_enabled:
        run_id = queue_analytics_run(session, reviewer, form)
        return RedirectResponse(f"/staff/analytics/runs/{run_id}", status_code=303)
    outcome = analytics_outcome(request, session, reviewer, form.question, form.report_filters())
    return analytics_page(request, session, reviewer, form=form, outcome=outcome,
                          status_code=503 if outcome.status == "unavailable" else 200)


@api_router.post("/ask")
def analytics_ask(request: Request, session: DatabaseSession, reviewer: Reviewer, form: AnalyticsRequest) -> AnalyticsOutcome:
    verify_csrf(request, form.csrf_token)
    if request.app.state.staff_agent_jobs_enabled:
        run_id = queue_analytics_run(session, reviewer, form)
        location = f"/api/v1/staff/analytics/runs/{run_id}"
        return JSONResponse(
            {"status": "pending", "run_id": run_id, "location": location},
            status_code=202, headers={"Location": location},
        )
    result = analytics_outcome(request, session, reviewer, form.question, form.report_filters())
    if result.status == "unavailable":
        raise HTTPException(status_code=503, detail=result.message)
    return result


# Create the background analytics run and redirect the user to its result.
def queue_analytics_run(session: DatabaseSession, reviewer: Reviewer, form: AnalyticsRequest) -> int:
    require_analytics_request(session, reviewer, form.question)
    job = queue_staff_agent(session, reviewer, "staff_analytics", form.question, filters=form.report_filters())
    run_id = job.id
    session.commit()
    return run_id


# Reload the saved run and render the corresponding scoped result or progress state.
@router.get("/analytics/runs/{job_id:int}")
def analytics_run(request: Request, session: DatabaseSession, reviewer: PageReviewer, job_id: int):
    job = staff_agent_run(session, reviewer, "staff_analytics", job_id)
    outcome = AnalyticsOutcome.model_validate(job.payload["result"]) if job.state == "sent" else None
    return analytics_page(request, session, reviewer, outcome=outcome, job=job)


@api_router.get("/runs/{job_id:int}")
def analytics_api_run(session: DatabaseSession, reviewer: Reviewer, job_id: int) -> AnalyticsOutcome:
    job = staff_agent_run(session, reviewer, "staff_analytics", job_id)
    if job.state == "sent":
        return AnalyticsOutcome.model_validate(job.payload["result"])
    return JSONResponse(
        {"status": job.state, "attempts": job.attempts, "error": job.last_error},
        status_code=503 if job.state == "failed" else 202,
    )


@api_router.get("/overview")
def analytics_overview(request: Request, session: DatabaseSession, reviewer: Reviewer, filters: FilterQuery) -> AnalyticsOutcome:
    result = analytics_outcome(request, session, reviewer, "Report statistics", filters, tool="report_statistics")
    if result.status == "unavailable":
        raise HTTPException(status_code=503, detail=result.message)
    return result


@api_router.get("/departments")
def analytics_departments(request: Request, session: DatabaseSession, reviewer: Reviewer, filters: FilterQuery) -> AnalyticsOutcome:
    result = analytics_outcome(request, session, reviewer, "Department workload", filters, tool="department_workload")
    if result.status == "unavailable":
        raise HTTPException(status_code=503, detail=result.message)
    return result
