# The deterministic Analytics Agent validates a staff question, chooses a reporting tool, executes it and records the decision.
import re
from datetime import datetime
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session
from typing_extensions import TypedDict

from balagh.analytics import (
    MAX_ANALYTICS_ROWS,
    OUT_OF_SCOPE,
    TOOLS,
    ToolName,
    Value,
    choose_tool,
    infer_category,
    run_tool,
    select_window,
)
from balagh.analytics_db import AnalyticsReader, AnalyticsUnavailable
from balagh.knowledge_ingestion import search_text
from balagh.management import ReportFilters
from balagh.models import MunicipalAudit, StaffUser

SENSITIVE = re.compile(
    r"\b(?:[A-Za-z]+://\S+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|[A-Za-z0-9_-]{24,})\b"
    r"|(?<!\w)\+?\d[\d .()-]{6,}\d(?!\w)"
)
AnalyticsDates = TypedDict("AnalyticsDates", {"from": str, "to": str})


class AnalyticsScope(TypedDict):
    department_id: int | None
    category: str | None
    status: str | None


# Defines the table shape returned to the staff UI; validation keeps columns and rows consistent.
class AnalyticsAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, revalidate_instances="always")

    data_source: str
    definition: str
    limitations: list[str]
    date_range: AnalyticsDates
    comparison: AnalyticsDates | None
    filters: AnalyticsScope
    columns: list[str] = Field(min_length=1)
    rows: list[list[Value]] = Field(max_length=MAX_ANALYTICS_ROWS)
    summary: dict[str, Value]

    @model_validator(mode="after")
    def validate_columns(self):
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("Every analytics row must match the registered columns.")
        return self


class AnalyticsOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")

    status: Literal["answered", "refused", "denied", "unavailable"]
    message: str
    tool: ToolName | None = None
    answer: AnalyticsAnswer | None = None

    @model_validator(mode="after")
    def validate_outcome(self):
        if ((self.status == "answered") != (self.answer is not None)
                or (self.status == "answered" and self.tool is None)):
            raise ValueError("An answered analytics run requires a tool and a structured result.")
        return self


# Resolve tool, time and category scope, run the bounded query, then package a structured result or safe abstention.
def evaluate_analytics(
    reader: AnalyticsReader | None,
    reviewer: StaffUser,
    question: str,
    filters: ReportFilters,
    now: datetime,
    *,
    tool: ToolName | None = None,
) -> AnalyticsOutcome:
    requested = tool or choose_tool(question)
    if requested is None:
        return AnalyticsOutcome(
            status="refused",
            message="Ask about scoped report counts, workload, overdue reports, hotspots, categories, or feedback.",
        )
    window = select_window(question, filters, reviewer, now.date())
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
    return AnalyticsOutcome(
        status="answered",
        message=title,
        tool=requested,
        answer=AnalyticsAnswer(
            data_source=source, definition=definition, limitations=limitations,
            date_range={"from": window.first_day.isoformat(), "to": window.last_day.isoformat()},
            comparison={
                "from": result.comparison.first_day.isoformat(),
                "to": result.comparison.last_day.isoformat(),
            } if result.comparison else None,
            filters={
                "department_id": reviewer.department_id if reviewer.role == "head" else filters.department_id or None,
                "category": window.filters.category or None,
                "status": filters.status or None,
            },
            columns=list(result.columns),
            rows=[list(row) for row in result.rows[:MAX_ANALYTICS_ROWS]],
            summary=result.summary,
        ),
    )


def denied_analytics(error: HTTPException) -> AnalyticsOutcome:
    return AnalyticsOutcome(status="denied", message=str(error.detail))


# Record the selected tool and safe aggregate outcome for accountability.
def audit_analytics(
    session: Session,
    municipality_id: str,
    actor_id: int,
    question: str,
    outcome: AnalyticsOutcome,
    *,
    job_id: int | None = None,
) -> None:
    display = "[redacted request]" if OUT_OF_SCOPE.search(search_text(question)) else SENSITIVE.sub(
        "[redacted]", " ".join(question.replace("\x00", "").split()),
    )
    answer = outcome.answer
    session.add(MunicipalAudit(
        municipality_id=municipality_id, actor_id=actor_id, action="analytics_request",
        subject_id=actor_id, before={}, after={
            "question": display, "question_sha256": sha256(question.encode()).hexdigest(),
            "tools": [outcome.tool] if outcome.tool else [], "status": outcome.status,
            "date_range": answer.date_range if answer else None,
            "filters": answer.filters if answer else None,
            "summary": {
                "rows": len(answer.rows) if answer else 0, "metrics": answer.summary if answer else {},
                "message": outcome.message,
            },
            **({"job_id": job_id} if job_id is not None else {}),
        },
    ))
