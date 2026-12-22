# Management workload page and report/PDF/CSV exports using the same scope and filters.
import csv
from datetime import UTC, datetime, timedelta
from io import StringIO
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import and_, func, or_, select

from balagh.management import (
    REPORT_EXPORT_LIMIT,
    ReportFilters,
    category_join,
    compliance,
    department_join,
    management_metrics,
    report_conditions,
    report_volume,
    reporting_window,
)
from balagh.models import (
    REPORT_STATUS_LABELS,
    Department,
    Report,
    ReportCategory,
    ReportEvent,
    StaffUser,
)
from balagh.operations_metrics import (
    feedback_metrics,
    processing_metrics,
    reassignment_metrics,
)
from balagh.permissions import report_scope
from balagh.report_pdf import report_pdf
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    require_action,
    scoped_report,
    templates,
)
from balagh.staff_exports import export_file, safe_csv_cell

router = APIRouter(prefix="/staff")
api_router = APIRouter(prefix="/api/v1/reports")
FilterQuery = Annotated[ReportFilters, Query()]


# Build report counts, deadlines, feedback and management data for the permitted date window.
@router.get("/workload")
def workload(request: Request, session: DatabaseSession, reviewer: PageReviewer, filters: FilterQuery):
    require_action(reviewer, "view_workload")
    now = datetime.now(UTC)
    window = reporting_window(filters, reviewer, now.date())
    conditions = report_conditions(window, reviewer)
    waiting = Report.status == "needs_information"
    rows = session.execute(
        select(
            Department.name.label("department"),
            StaffUser.username.label("employee"),
            func.count().filter(~waiting).label("active"),
            func.count().filter(waiting).label("waiting"),
            func.count().filter(Report.operational_due_at < now).label("overdue"),
        )
        .select_from(Report)
        .outerjoin(Department, department_join())
        .outerjoin(StaffUser, and_(
            StaffUser.id == Report.assignee_id, StaffUser.municipality_id == Report.municipality_id,
        ))
        .where(*conditions, Report.status.not_in(("closed", "rejected")))
        .group_by(Department.id, Department.name, StaffUser.id, StaffUser.username)
        .order_by(Department.name, StaffUser.username)
    ).all()
    category_scope = [ReportCategory.municipality_id == reviewer.municipality_id]
    if reviewer.role == "head":
        category_scope.append(or_(
            ReportCategory.department_id == reviewer.department_id,
            ReportCategory.code.in_(select(Report.category).where(report_scope(reviewer))),
        ))
    categories = session.scalars(select(ReportCategory).where(*category_scope).order_by(ReportCategory.name)).all()
    departments = session.scalars(
        select(Department).where(Department.municipality_id == reviewer.municipality_id).order_by(Department.name)
    ).all() if reviewer.role == "admin" else []
    today = now.date()
    week = filters.model_copy(update={"date_from": today - timedelta(days=today.weekday()), "date_to": today})
    month = filters.model_copy(update={"date_from": today.replace(day=1), "date_to": today})
    return templates.TemplateResponse(
        request, "workload.html", {
            "reviewer": reviewer, "rows": rows, "metrics": management_metrics(session, conditions, now),
            "volume": report_volume(session, conditions), "compliance": compliance, "filters": filters,
            "reassignments": reassignment_metrics(session, conditions), "feedback": feedback_metrics(session, conditions),
            "processing": processing_metrics(session, conditions),
            "categories": categories, "departments": departments, "date_from": window.first_day,
            "date_to": window.last_day, "query": window.query_string(),
            "week": reporting_window(week, reviewer, today).query_string(),
            "month": reporting_window(month, reviewer, today).query_string(),
        },
    )


@router.get("/workload.csv")
def export_reports(session: DatabaseSession, reviewer: PageReviewer, filters: FilterQuery):
    require_action(reviewer, "view_workload")
    window = reporting_window(filters, reviewer, datetime.now(UTC).date())
    records = session.execute(
        select(
            Report.id, Report.created_at, Report.status, func.coalesce(ReportCategory.name, Report.category),
            Department.name, Report.priority, Report.description,
        )
        .select_from(Report)
        .outerjoin(Department, department_join())
        .outerjoin(ReportCategory, category_join())
        .where(*report_conditions(window, reviewer))
        .order_by(Report.created_at.desc(), Report.id.desc())
        .limit(REPORT_EXPORT_LIMIT + 1)
    ).all()
    if len(records) > REPORT_EXPORT_LIMIT:
        raise HTTPException(status_code=422, detail="Narrow your filters to export up to 10,000 reports.")
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("Reference", "Submitted (UTC)", "Status", "Category", "Department (official or provisional)",
                     "Official priority", "Confirmed description"))
    for report_id, submitted, status, category, department, priority, description in records:
        writer.writerow(map(safe_csv_cell, (
            f"BLG-{report_id:06d}", submitted.astimezone(UTC).isoformat(), REPORT_STATUS_LABELS[status],
            category, department, priority, description,
        )))
    return export_file(stream.getvalue().encode("utf-8-sig"), "text/csv",
                       f"balagh-reports-{window.first_day}-{window.last_day}.csv")


def duration(value) -> str:
    return f"{value:.1f} h" if value is not None else "No measured time"


# Render a filtered management PDF for the authorized staff member.
@router.get("/workload.pdf")
def export_management(session: DatabaseSession, reviewer: PageReviewer, filters: FilterQuery):
    require_action(reviewer, "view_workload")
    now = datetime.now(UTC)
    window = reporting_window(filters, reviewer, now.date())
    conditions = report_conditions(window, reviewer)
    metrics = management_metrics(session, conditions, now)
    reassignments = reassignment_metrics(session, conditions)
    feedback = feedback_metrics(session, conditions)
    processing = processing_metrics(session, conditions)
    department_name = session.scalar(select(Department.name).where(
        Department.id == (reviewer.department_id if reviewer.role == "head" else filters.department_id),
        Department.municipality_id == reviewer.municipality_id,
    ))
    category_name = session.scalar(select(ReportCategory.name).where(
        ReportCategory.code == filters.category, ReportCategory.municipality_id == reviewer.municipality_id,
    ))
    groups = [
        ("Report filters", (
            f"Submitted {window.first_day} through {window.last_day} UTC",
            f"Department: {department_name or ('No matching department' if filters.department_id else 'All in scope')}",
            f"Category: {category_name or filters.category or 'All'}",
            f"Status: {REPORT_STATUS_LABELS.get(filters.status, 'All')}",
        )),
        ("Counts", (f"{metrics.total} reports", f"{metrics.overdue} currently overdue")),
        ("Review", (
            f"{metrics.review_count} first decisions, excluding time waiting for the citizen",
            f"Average {duration(metrics.review_average)} | Median {duration(metrics.review_median)}",
            f"On target: {compliance(metrics.review_met, metrics.review_targets)}",
        )),
        ("Verified resolution", (
            f"{metrics.resolution_count} closures verified after acceptance",
            f"Average {duration(metrics.resolution_average)} | Median {duration(metrics.resolution_median)}",
            f"On target: {compliance(metrics.resolution_met, metrics.resolution_targets)}",
        )),
        ("Reassignments and citizen feedback", (
            f"Reports reassigned: {compliance(reassignments['reassigned'], reassignments['reports']) if reassignments['reports'] else 'No reports'}",
            f"Average rating: {feedback['average_rating']} / 5 ({feedback['responses']} responses)"
            if feedback["responses"] else "No citizen feedback in this selection",
        )),
        ("Processing", (
            f"{processing['jobs']} report jobs | {processing['pending']} pending | {processing['failed']} failed",
            f"Staff decisions: {processing['applied']} applied, {processing['dismissed']} dismissed",
        )),
        ("Reports by department, category and status", (
            f"{row.department} / {row.category} / {REPORT_STATUS_LABELS[row.status]}: {row.total}"
            for row in report_volume(session, conditions)
        )),
        ("Measurement notes", (
            (
                "Target rates use completed milestones with a recorded deadline. Open work and old records "
                "without the required events or deadlines are excluded from those rates."
            ),
        )),
    ]
    return export_file(report_pdf("Management summary", groups), "application/pdf",
                       f"balagh-management-{window.first_day}-{window.last_day}.pdf")


@router.get("/reports/{report_id}/summary.pdf")
def export_report_summary(session: DatabaseSession, reviewer: PageReviewer, report_id: int):
    require_action(reviewer, "view_workload")
    report = scoped_report(session, reviewer, report_id)
    category = session.scalar(select(ReportCategory.name).where(
        ReportCategory.code == report.category, ReportCategory.municipality_id == report.municipality_id,
    ))
    department = session.scalar(select(Department.name).where(
        Department.id == (report.department_id or report.provisional_department_id),
        Department.municipality_id == report.municipality_id,
    ))
    resolution = session.scalar(
        select(ReportEvent.reason).where(ReportEvent.report_id == report.id, ReportEvent.action == "resolution_submitted")
        .order_by(ReportEvent.id.desc()).limit(1)
    )
    location = report.written_location or "Location unavailable"
    if report.latitude is not None and report.longitude is not None:
        location = f"{report.latitude:.6f}, {report.longitude:.6f}"
    groups = [
        ("Report details", (
            f"Submitted {report.created_at.astimezone(UTC):%Y-%m-%d %H:%M UTC}",
            f"Status: {REPORT_STATUS_LABELS[report.status]}",
            f"Category: {category or report.category}",
            f"{'Department' if report.department_id else 'Provisional department'}: {department or 'Unassigned'}",
            f"Official priority: {report.priority or 'Awaiting review'}",
        )),
        ("Confirmed description", (report.description,)),
        ("Location", (location,)),
    ]
    if resolution:
        groups.append(("Resolution note", (resolution,)))
    return export_file(report_pdf(f"Report {report.reference}", groups), "application/pdf", f"{report.reference}.pdf")


@api_router.get("/export.csv")
def export_reports_api(session: DatabaseSession, reviewer: Reviewer, filters: FilterQuery):
    return export_reports(session, reviewer, filters)


@api_router.get("/{report_id}/pdf")
def export_report_api(session: DatabaseSession, reviewer: Reviewer, report_id: int):
    return export_report_summary(session, reviewer, report_id)
