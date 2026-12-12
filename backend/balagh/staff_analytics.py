import re
from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from balagh.analytics import (
    MAX_ANALYTICS_ROWS,
    MAX_QUESTION_LENGTH,
    OUT_OF_SCOPE,
    TOOLS,
    ToolName,
    choose_tool,
    infer_category,
    run_tool,
    select_window,
)
from balagh.analytics_db import AnalyticsUnavailable
from balagh.db import municipal_categories
from balagh.knowledge_ingestion import search_text
from balagh.management import ReportFilters
from balagh.models import Department, MunicipalAudit
from balagh.permissions import staff_can
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    require_action,
    templates,
    verify_csrf,
)

router = APIRouter(prefix="/staff")
api_router = APIRouter(prefix="/api/v1/staff/analytics")
FilterQuery = Annotated[ReportFilters, Query()]
SENSITIVE = re.compile(
    r"\b(?:[A-Za-z]+://\S+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|[A-Za-z0-9_-]{24,})\b"
    r"|(?<!\w)\+?\d[\d .()-]{6,}\d(?!\w)"
)


class AnalyticsRequest(ReportFilters):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    csrf_token: str = Field(max_length=128)

    def report_filters(self) -> ReportFilters:
        return ReportFilters.model_validate(self.model_dump(exclude={"question", "csrf_token"}))


class AnalyticsOutcome(BaseModel):
    status: str
    message: str
    tool: ToolName | None = None
    answer: dict | None = None


def write_analytics_audit(session, reviewer, question: str, outcome: AnalyticsOutcome) -> None:
    display = "[redacted request]" if OUT_OF_SCOPE.search(search_text(question)) else SENSITIVE.sub(
        "[redacted]", " ".join(question.replace("\x00", "").split()),
    )
    answer = outcome.answer or {}
    session.add(MunicipalAudit(
        municipality_id=reviewer.municipality_id, actor_id=reviewer.id, action="analytics_request",
        subject_id=reviewer.id, before={}, after={
            "question": display, "question_sha256": sha256(question.encode()).hexdigest(),
            "tools": [outcome.tool] if outcome.tool else [], "status": outcome.status,
            "date_range": answer.get("date_range"), "filters": answer.get("filters"),
            "summary": {"rows": len(answer.get("rows", ())), "metrics": answer.get("summary", {}),
                        "message": outcome.message},
        },
    ))
    session.commit()


def analytics_outcome(
    request: Request, session: DatabaseSession, reviewer: Reviewer, question: str, filters: ReportFilters, *,
    tool: ToolName | None = None,
) -> AnalyticsOutcome:
    requested = tool or choose_tool(question)
    if not staff_can(reviewer, "view_workload"):
        outcome = AnalyticsOutcome(status="denied", message="Analytics requires a Head or Administrator.")
        write_analytics_audit(session, reviewer, question, outcome)
        raise HTTPException(status_code=403, detail=outcome.message)
    if requested is None:
        outcome = AnalyticsOutcome(
            status="refused", message="Ask about scoped report counts, workload, overdue reports, hotspots, categories, or feedback.",
        )
    else:
        now = datetime.now(UTC)
        try:
            window = select_window(question, filters, reviewer, now.date())
            reader = request.app.state.analytics_reader
            if reader is None:
                raise AnalyticsUnavailable("The read-only analytics connection is not configured.")
            with reader.open() as query:
                if tool is None and requested != "department_workload":
                    window = infer_category(query, window, question, reviewer)
                result = run_tool(query, requested, window, reviewer, now)
            title, source, definition = TOOLS[requested]
            limitations = [
                "Counts use reports within your current authorization and the displayed submission dates.",
                "Dates selected in the form take precedence over dates in the question.",
            ]
            if requested == "report_statistics":
                limitations.append("Timing excludes missing milestones and review time waiting for the citizen.")
            if requested == "feedback_analysis":
                limitations.append("A comment may match multiple topics. Individual comments are excluded.")
            if len(result.rows) > MAX_ANALYTICS_ROWS:
                limitations.append("The result lists the first 1,000 rows. Narrow the filters to see additional rows.")
            outcome = AnalyticsOutcome(
                status="answered", message=title, tool=requested, answer={
                    "data_source": source, "definition": definition, "limitations": limitations,
                    "date_range": {"from": window.first_day.isoformat(), "to": window.last_day.isoformat()},
                    "comparison": {"from": result.comparison.first_day.isoformat(), "to": result.comparison.last_day.isoformat()}
                    if result.comparison else None,
                    "filters": {
                        "department_id": reviewer.department_id if reviewer.role == "head" else filters.department_id or None,
                        "category": window.filters.category or None, "status": filters.status or None,
                    },
                    "columns": result.columns, "rows": result.rows[:MAX_ANALYTICS_ROWS], "summary": result.summary,
                },
            )
        except AnalyticsUnavailable as error:
            outcome = AnalyticsOutcome(status="unavailable", message=str(error))
        except HTTPException as error:
            outcome = AnalyticsOutcome(status="denied", message=str(error.detail))
            write_analytics_audit(session, reviewer, question, outcome)
            raise
    write_analytics_audit(session, reviewer, question, outcome)
    return outcome


def analytics_page(request, session, reviewer, *, form=None, outcome=None, status_code=200):
    categories = municipal_categories(session, reviewer.municipality_id)
    departments = []
    if reviewer.role == "admin":
        departments = session.scalars(select(Department).where(
            Department.municipality_id == reviewer.municipality_id,
        ).order_by(Department.name)).all()
    form = form or ReportFilters()
    return templates.TemplateResponse(request, "analytics.html", {
        "reviewer": reviewer, "form": form, "outcome": outcome,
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
    outcome = analytics_outcome(request, session, reviewer, form.question, form.report_filters())
    return analytics_page(request, session, reviewer, form=form, outcome=outcome,
                          status_code=503 if outcome.status == "unavailable" else 200)


@api_router.post("/ask")
def analytics_ask(request: Request, session: DatabaseSession, reviewer: Reviewer, form: AnalyticsRequest) -> AnalyticsOutcome:
    verify_csrf(request, form.csrf_token)
    result = analytics_outcome(request, session, reviewer, form.question, form.report_filters())
    if result.status == "unavailable":
        raise HTTPException(status_code=503, detail=result.message)
    return result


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
