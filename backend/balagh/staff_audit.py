# Scoped municipal/report audit queries, timeline displays and CSV exports.
import csv
from datetime import UTC, date, datetime, time
from io import StringIO
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, case, func, literal, select, union_all

from balagh.management import REPORT_EXPORT_LIMIT, ReportFilters, reporting_window
from balagh.models import MunicipalAudit, Report, ReportEvent, StaffUser
from balagh.permissions import report_scope
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    require_action,
    scoped_report,
    templates,
)
from balagh.staff_exports import export_file, safe_csv_cell
from balagh.triage.review import APPLIED, DISMISSED

router = APIRouter(prefix="/staff")
api_router = APIRouter(prefix="/api/v1")
AUDIT_PAGE_SIZE = 100


class AuditFilters(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    report_id: int | None = Field(default=None, gt=0)
    source: Literal["all", "reports", "configuration"] = "all"
    offset: int = Field(default=0, ge=0, le=1_000_000)

    @field_validator("report_id", mode="before")
    @classmethod
    def blank_report_is_unfiltered(cls, value):
        return None if value == "" else value


AuditQuery = Annotated[AuditFilters, Query()]


# Read permitted report and municipal events with the same event/date filters as the UI.
def read_audit(session, reviewer, filters: AuditFilters, *, limit: int, offset: int = 0):
    require_action(reviewer, "view_workload")
    if filters.source == "configuration":
        require_action(reviewer, "administer")
    if filters.report_id is not None:
        if filters.source == "configuration":
            raise HTTPException(status_code=422, detail="Configuration events do not have report references.")
        scoped_report(session, reviewer, filters.report_id)
    window = reporting_window(
        ReportFilters(date_from=filters.date_from, date_to=filters.date_to), reviewer, datetime.now(UTC).date(),
    )
    start = datetime.combine(window.first_day, time.min, tzinfo=UTC)
    end = datetime.combine(window.last_day, time.max, tzinfo=UTC)
    queries = []
    if filters.source != "configuration":
        report_query = (
            select(
                ReportEvent.id.label("event_id"), literal("report").label("source"),
                ReportEvent.created_at, ReportEvent.action, Report.id.label("subject_id"),
                case(
                    (ReportEvent.actor_citizen_id.is_not(None), "Citizen"),
                    (ReportEvent.actor_id.is_not(None), func.coalesce(StaffUser.username, "Staff")),
                    else_="System",
                ).label("actor"),
                ReportEvent.previous_status, ReportEvent.new_status,
            )
            .select_from(ReportEvent)
            .join(Report, Report.id == ReportEvent.report_id)
            .outerjoin(StaffUser, and_(
                StaffUser.id == ReportEvent.actor_id, StaffUser.municipality_id == Report.municipality_id,
            ))
            .where(report_scope(reviewer), ReportEvent.created_at.between(start, end))
        )
        suggestion_query = (
            select(
                MunicipalAudit.id.label("event_id"), literal("report").label("source"),
                MunicipalAudit.created_at,
                func.concat(
                    MunicipalAudit.after["suggestion"].as_string(),
                    case((MunicipalAudit.action == APPLIED, "_suggestion_applied"), else_="_suggestion_dismissed"),
                ).label("action"),
                Report.id.label("subject_id"),
                func.coalesce(StaffUser.username, "Staff").label("actor"),
                literal(None).label("previous_status"), literal(None).label("new_status"),
            )
            .select_from(MunicipalAudit)
            .join(Report, and_(
                Report.id == MunicipalAudit.subject_id, Report.municipality_id == MunicipalAudit.municipality_id,
            ))
            .outerjoin(StaffUser, and_(
                StaffUser.id == MunicipalAudit.actor_id, StaffUser.municipality_id == Report.municipality_id,
            ))
            .where(
                report_scope(reviewer), MunicipalAudit.created_at.between(start, end),
                MunicipalAudit.action.in_((APPLIED, DISMISSED)),
            )
        )
        if filters.report_id is not None:
            report_query = report_query.where(Report.id == filters.report_id)
            suggestion_query = suggestion_query.where(Report.id == filters.report_id)
        queries.extend((report_query, suggestion_query))
    if reviewer.role == "admin" and filters.source != "reports" and filters.report_id is None:
        queries.append(
            select(
                MunicipalAudit.id.label("event_id"), literal("configuration").label("source"),
                MunicipalAudit.created_at, MunicipalAudit.action, MunicipalAudit.subject_id,
                func.coalesce(StaffUser.username, "Staff").label("actor"),
                literal(None).label("previous_status"), literal(None).label("new_status"),
            )
            .select_from(MunicipalAudit)
            .outerjoin(StaffUser, and_(
                StaffUser.id == MunicipalAudit.actor_id, StaffUser.municipality_id == MunicipalAudit.municipality_id,
            ))
            .where(
                MunicipalAudit.municipality_id == reviewer.municipality_id, MunicipalAudit.created_at.between(start, end),
                MunicipalAudit.action.not_in((APPLIED, DISMISSED)),
            )
        )
    events = (union_all(*queries) if len(queries) > 1 else queries[0]).subquery()
    rows = session.execute(
        select(events).order_by(events.c.created_at.desc(), events.c.source, events.c.event_id.desc(), events.c.action)
        .offset(offset).limit(limit)
    ).mappings().all()
    return [{**row, "created_at": row["created_at"].astimezone(UTC)} for row in rows], window


def audit_query_string(filters: AuditFilters, window, offset: int = 0) -> str:
    return urlencode({
        "date_from": window.first_day, "date_to": window.last_day, "source": filters.source,
        **({"report_id": filters.report_id} if filters.report_id else {}), **({"offset": offset} if offset else {}),
    })


@router.get("/audit")
def audit_log(request: Request, session: DatabaseSession, reviewer: PageReviewer, filters: AuditQuery):
    rows, window = read_audit(session, reviewer, filters, limit=AUDIT_PAGE_SIZE + 1, offset=filters.offset)
    return templates.TemplateResponse(request, "audit_log.html", {
        "reviewer": reviewer, "rows": rows[:AUDIT_PAGE_SIZE], "window": window, "filters": filters,
        "download": audit_query_string(filters, window),
        "previous": audit_query_string(filters, window, max(0, filters.offset - AUDIT_PAGE_SIZE)) if filters.offset else "",
        "next": audit_query_string(filters, window, filters.offset + AUDIT_PAGE_SIZE) if len(rows) > AUDIT_PAGE_SIZE else "",
    })


# Serialize the authorized audit result to a downloadable CSV.
@router.get("/audit.csv")
def export_audit(session: DatabaseSession, reviewer: PageReviewer, filters: AuditQuery):
    rows, window = read_audit(session, reviewer, filters, limit=REPORT_EXPORT_LIMIT + 1)
    if len(rows) > REPORT_EXPORT_LIMIT:
        raise HTTPException(status_code=422, detail="Narrow your filters to export up to 10,000 events.")
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("Time (UTC)", "Source", "Event", "Subject", "Actor", "Previous status", "New status"))
    for row in rows:
        subject = f"BLG-{row['subject_id']:06d}" if row["source"] == "report" else row["subject_id"]
        writer.writerow(map(safe_csv_cell, (
            row["created_at"].astimezone(UTC).isoformat(), row["source"], row["action"], subject, row["actor"],
            row["previous_status"], row["new_status"],
        )))
    return export_file(stream.getvalue().encode("utf-8-sig"), "text/csv",
                       f"balagh-audit-{window.first_day}-{window.last_day}.csv")


def audit_result(session, reviewer, filters):
    rows, window = read_audit(session, reviewer, filters, limit=AUDIT_PAGE_SIZE + 1, offset=filters.offset)
    return {
        "date_from": window.first_day, "date_to": window.last_day, "events": rows[:AUDIT_PAGE_SIZE],
        "next_offset": filters.offset + AUDIT_PAGE_SIZE if len(rows) > AUDIT_PAGE_SIZE else None,
    }


@api_router.get("/staff/audit")
def scoped_report_audit(session: DatabaseSession, reviewer: Reviewer, filters: AuditQuery):
    if filters.source == "configuration":
        raise HTTPException(status_code=403, detail="This endpoint shows report events.")
    return audit_result(session, reviewer, filters.model_copy(update={"source": "reports"}))


@api_router.get("/admin/audit-logs")
def municipal_audit(session: DatabaseSession, reviewer: Reviewer, filters: AuditQuery):
    require_action(reviewer, "administer")
    return audit_result(session, reviewer, filters)
