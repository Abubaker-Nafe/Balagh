# Shared report date/category/status filtering and time/compliance aggregates for management and exports.
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import urlencode

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, select

from balagh.models import (
    REPORT_STATUS_LABELS,
    Department,
    Report,
    ReportCategory,
    ReportEvent,
    StaffUser,
)
from balagh.permissions import report_scope

REPORT_EXPORT_LIMIT = 10_000


class ReportFilters(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    category: str = Field(default="", max_length=32)
    status: str = Field(default="", max_length=20)
    department_id: int = Field(default=0, ge=0)


@dataclass(frozen=True)
class ReportingWindow:
    first_day: date
    last_day: date
    filters: ReportFilters

    def query_string(self) -> str:
        return urlencode({
            "date_from": self.first_day, "date_to": self.last_day,
            "category": self.filters.category, "status": self.filters.status,
            "department_id": self.filters.department_id,
        })


# Resolve an inclusive date selection into UTC query boundaries.
def reporting_window(filters: ReportFilters, reviewer: StaffUser, today: date) -> ReportingWindow:
    last_day = filters.date_to or today
    first_day = filters.date_from or date.fromordinal(max(1, last_day.toordinal() - 29))
    if first_day > last_day:
        raise HTTPException(status_code=422, detail="The start date must be on or before the end date.")
    if filters.status and filters.status not in REPORT_STATUS_LABELS:
        raise HTTPException(status_code=422, detail="Choose a valid report status.")
    if filters.department_id and reviewer.role in ("head", "employee") and filters.department_id != reviewer.department_id:
        raise HTTPException(status_code=403, detail="Choose your own department.")
    return ReportingWindow(first_day, last_day, filters)


# Create the reusable report-filter predicates for the authorized staff view.
def report_conditions(window: ReportingWindow, reviewer: StaffUser):
    filters = window.filters
    conditions = [
        report_scope(reviewer),
        Report.created_at >= datetime.combine(window.first_day, time.min, tzinfo=UTC),
        Report.created_at <= datetime.combine(window.last_day, time.max, tzinfo=UTC),
    ]
    if filters.category:
        conditions.append(Report.category == filters.category)
    if filters.status:
        conditions.append(Report.status == filters.status)
    if filters.department_id:
        conditions.append(func.coalesce(Report.department_id, Report.provisional_department_id) == filters.department_id)
    return conditions


def department_join():
    return and_(
        Department.id == func.coalesce(Report.department_id, Report.provisional_department_id),
        Department.municipality_id == Report.municipality_id,
    )


def category_join():
    return and_(ReportCategory.code == Report.category, ReportCategory.municipality_id == Report.municipality_id)


# Derive operational counts and timing metrics from scoped report data.
def management_metrics(session, conditions, now):
    reports = (
        select(
            Report.id, Report.status, Report.created_at, Report.closed_at, Report.closure_type,
            Report.review_due_at, Report.resolution_due_at, Report.operational_due_at.label("current_due"),
        )
        .where(*conditions)
        .cte("scoped_reports")
    )
    changes = (
        select(
            ReportEvent.report_id, ReportEvent.new_status, ReportEvent.created_at.label("at"),
            func.lead(ReportEvent.created_at).over(
                partition_by=ReportEvent.report_id, order_by=(ReportEvent.created_at, ReportEvent.id),
            ).label("next_at"),
        )
        .join(reports, reports.c.id == ReportEvent.report_id)
        .where(ReportEvent.new_status.is_not(None))
        .cte("status_changes")
    )
    milestones = (
        select(
            changes.c.report_id,
            func.min(changes.c.at).filter(changes.c.new_status.in_(("accepted", "rejected"))).label("reviewed_at"),
            func.max(changes.c.at).filter(changes.c.new_status == "accepted").label("accepted_at"),
        )
        .group_by(changes.c.report_id)
        .cte("report_milestones")
    )
    # Review time excludes completed citizen waits before the first decision.
    # A wait after that decision may have extended the current stored deadline.
    waits = (
        select(
            changes.c.report_id,
            func.sum(changes.c.next_at - changes.c.at)
            .filter(changes.c.next_at <= milestones.c.reviewed_at).label("before_review"),
            func.sum(changes.c.next_at - changes.c.at)
            .filter(changes.c.at >= milestones.c.reviewed_at).label("after_review"),
        )
        .join(milestones, milestones.c.report_id == changes.c.report_id)
        .where(changes.c.new_status == "needs_information", changes.c.next_at.is_not(None))
        .group_by(changes.c.report_id)
        .cte("citizen_waits")
    )
    review_hours = func.extract("epoch", milestones.c.reviewed_at - reports.c.created_at
                              - func.coalesce(waits.c.before_review, timedelta())) / 3600
    adjusted_review_due = reports.c.review_due_at - func.coalesce(waits.c.after_review, timedelta())
    verified = and_(
        reports.c.status == "closed", reports.c.closure_type == "verified",
        reports.c.closed_at >= milestones.c.accepted_at,
    )
    resolution_hours = case((verified, func.extract("epoch", reports.c.closed_at - milestones.c.accepted_at) / 3600))
    review_target = and_(milestones.c.reviewed_at.is_not(None), reports.c.review_due_at.is_not(None))
    resolution_target = and_(verified, reports.c.resolution_due_at.is_not(None))
    return session.execute(
        select(
            func.count().label("total"),
            func.count().filter(reports.c.current_due < now).label("overdue"),
            func.count(review_hours).label("review_count"),
            func.avg(review_hours).label("review_average"),
            func.percentile_cont(0.5).within_group(review_hours).label("review_median"),
            func.count().filter(review_target).label("review_targets"),
            func.count().filter(review_target, milestones.c.reviewed_at <= adjusted_review_due).label("review_met"),
            func.count(resolution_hours).label("resolution_count"),
            func.avg(resolution_hours).label("resolution_average"),
            func.percentile_cont(0.5).within_group(resolution_hours).label("resolution_median"),
            func.count().filter(resolution_target).label("resolution_targets"),
            func.count().filter(resolution_target, reports.c.closed_at <= reports.c.resolution_due_at).label("resolution_met"),
        )
        .select_from(reports)
        .outerjoin(milestones, milestones.c.report_id == reports.c.id)
        .outerjoin(waits, waits.c.report_id == reports.c.id)
    ).one()


def report_volume(session, conditions, *, limit: int | None = None):
    department = func.coalesce(Department.name, "Unassigned department")
    category = func.coalesce(ReportCategory.name, Report.category)
    return session.execute(
        select(department.label("department"), category.label("category"), Report.status.label("status"), func.count().label("total"))
        .select_from(Report)
        .outerjoin(Department, department_join())
        .outerjoin(ReportCategory, category_join())
        .where(*conditions)
        .group_by(department, category, Report.status)
        .order_by(department, category, Report.status)
        .limit(limit)
    ).all()


# Calculate compliance using reports that have the applicable deadline and milestone.
def compliance(met: int, eligible: int) -> str:
    return f"{100 * met / eligible:.1f}% ({met}/{eligible})" if eligible else "No measured targets"
