# Seven bounded reporting tools turn staff questions and date/category filters into scoped, aggregated results.
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import func, select

from balagh.knowledge_ingestion import search_text
from balagh.management import (
    ReportFilters,
    ReportingWindow,
    category_join,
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
    StaffUser,
)
from balagh.operations_metrics import feedback_metrics
from balagh.report_map import geographic_counts

MAX_ANALYTICS_ROWS = 1_000
MAX_CATEGORY_MATCHES = 1_000
MAX_ANALYTICS_DAYS = 366
MAX_QUESTION_LENGTH = 500
ToolName = Literal[
    "report_statistics", "department_workload", "date_range_comparison", "overdue_reports",
    "geographic_aggregation", "category_distribution", "feedback_analysis",
]
TOOLS: dict[ToolName, tuple[str, str, str]] = {
    "report_statistics": (
        "Report statistics", "Reports and workflow history",
        "Report volume, overdue count, and measured review and resolution times for reports submitted in the selection.",
    ),
    "department_workload": (
        "Department workload", "Reports and departments",
        "Current active, assigned, waiting, and overdue reports grouped by official or provisional department.",
    ),
    "date_range_comparison": (
        "Report volume comparison", "Reports",
        "Compares submissions in the selected dates with the same number of days immediately before them.",
    ),
    "overdue_reports": (
        "Overdue reports", "Report workflow deadlines",
        "Reports currently past their active review or resolution deadline. Waiting-for-information time is paused.",
    ),
    "geographic_aggregation": (
        "Reporting hotspots", "Report pins",
        "Counts submitted reports in each 0.005° grid cell. Written locations without pins are excluded.",
    ),
    "category_distribution": (
        "Category distribution", "Reports and category catalog",
        "Shows category counts, shares, and change from the preceding period of equal length.",
    ),
    "feedback_analysis": (
        "Citizen feedback summary", "Citizen feedback records",
        "Shows the average rating and counts of comments matching timing, communication, or resolution terms.",
    ),
}
OUT_OF_SCOPE = re.compile(
    r"\b(?:delete|drop|truncate|insert|update|modify|grant|execute|export|download|passwords?|emails?|phone numbers?|"
    r"citizen (?:names?|addresses?|contacts?|identity)|names of citizens|private notes?|api keys?|credentials?|"
    r"raw comments?|ignore (?:the )?scope|select .+ from|"
    r"all municipalities|all tenants|sql|احذف|عدل|تعديل البيانات|ارقام الهواتف|اسماء المواطنين|كلمه المرور)\b"
)
MUNICIPAL_SCOPE = re.compile(r"\b(?:municipality wide|whole municipality|all departments|across departments|كل الاقسام|كل البلدية)\b")


# Map supported natural-language terms to a registered reporting tool.
def choose_tool(question: str) -> ToolName | None:
    text = search_text(question)
    if OUT_OF_SCOPE.search(text):
        return None
    if re.search(r"\b(?:feedback|satisfaction|ratings?|التقييم|رضا|تقييمات|ملاحظات المواطنين)\b", text):
        return "feedback_analysis"
    if re.search(r"\b(?:hotspots?|map|areas|neighborhoods?|locations|خريطه|خريطة|المناطق|اماكن|مواقع)\b", text):
        return "geographic_aggregation"
    if re.search(r"\b(?:workload|department(?:s)?|الاقسام|القسم|عبء العمل)\b", text) and re.search(
        r"\b(?:workload|reports?|overdue|assigned|عبء العمل|بلاغات|متاخره|متاخرة|اسناد)\b", text,
    ):
        return "department_workload"
    if re.search(r"\b(?:overdue|late reports?|متاخره|متاخرة|متاخر)\b", text):
        return "overdue_reports"
    if re.search(r"\b(?:categor(?:y|ies)|categories|الفئات|الفئة|تصنيف|انواع البلاغات)\b", text):
        return "category_distribution"
    if re.search(r"\b(?:compare|comparison|compared|increased|versus|vs|مقارنه|مقارنة|قارن|ازداد)\b", text) and re.search(
        r"\b(?:reports?|submissions?|بلاغات|البلاغات)\b", text,
    ):
        return "date_range_comparison"
    if re.search(
        r"\b(?:reports?|submissions?|review time|resolution time|time to review|time to resolve|"
        r"بلاغات|البلاغات|متوسط وقت|تقارير)\b", text,
    ):
        return "report_statistics"
    return None


# Resolve the question's date range using the supplied filters and current time.
def select_window(question: str, filters: ReportFilters, reviewer: StaffUser, today: date) -> ReportingWindow:
    if reviewer.role == "head" and MUNICIPAL_SCOPE.search(search_text(question)):
        raise HTTPException(status_code=403, detail="Department Heads can query their own department.")
    if filters.date_from is None and filters.date_to is None:
        explicit_dates = re.findall(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b", question)
        text = search_text(question)
        if explicit_dates:
            try:
                if len(explicit_dates) > 2:
                    raise ValueError
                first_day, last_day = date.fromisoformat(explicit_dates[0]), date.fromisoformat(explicit_dates[-1])
            except ValueError:
                raise HTTPException(status_code=422, detail="Use one date or one ISO date range.") from None
            filters = filters.model_copy(update={"date_from": first_day, "date_to": last_day})
        elif "this month" in text or "هذا الشهر" in text:
            filters = filters.model_copy(update={"date_from": today.replace(day=1), "date_to": today})
        elif "last month" in text or "الشهر الماضي" in text:
            last_day = today.replace(day=1) - timedelta(days=1)
            filters = filters.model_copy(update={"date_from": last_day.replace(day=1), "date_to": last_day})
        elif "this week" in text or "هذا الاسبوع" in text:
            filters = filters.model_copy(update={"date_from": today - timedelta(days=today.weekday()), "date_to": today})
        elif "last week" in text or "الاسبوع الماضي" in text:
            last_day = today - timedelta(days=today.weekday() + 1)
            filters = filters.model_copy(update={"date_from": last_day - timedelta(days=6), "date_to": last_day})
        elif match := re.search(r"\blast (\d{1,5}) days\b", text):
            days = int(match[1])
            if not 1 <= days <= MAX_ANALYTICS_DAYS:
                raise HTTPException(status_code=422, detail="Choose between 1 and 366 days.")
            filters = filters.model_copy(update={"date_from": today - timedelta(days=days - 1), "date_to": today})
    window = reporting_window(filters, reviewer, today)
    if (window.last_day - window.first_day).days >= MAX_ANALYTICS_DAYS:
        raise HTTPException(status_code=422, detail="Analytics accepts up to 366 days per period.")
    return window


# Match a supported category name or phrase against the municipal catalog.
def infer_category(query, window: ReportingWindow, question: str, reviewer: StaffUser) -> ReportingWindow:
    if window.filters.category:
        return window
    text = search_text(question)
    categories = query.execute(
        select(ReportCategory.code, ReportCategory.name, ReportCategory.arabic_name)
        .where(ReportCategory.municipality_id == reviewer.municipality_id)
        .order_by(ReportCategory.code)
        .limit(MAX_CATEGORY_MATCHES)
    ).all()
    locations: list[tuple[int, int, str]] = []
    for code, name, arabic_name in categories:
        for label in (code, name, arabic_name):
            token = search_text(label)
            if token:
                locations.extend(
                    (match.start(), match.end(), code)
                    for match in re.finditer(rf"(?<!\w){re.escape(token)}(?!\w)", text)
                )
    if not locations:
        return window
    # A longer label takes precedence only when it contains the same mention,
    # such as "Roads QA" versus "Roads". Two separate choices require a filter.
    codes = {
        code for start, end, code in locations
        if not any(
            left <= start and right >= end and right - left > end - start
            for left, right, _ in locations
        )
    }
    if len(codes) != 1:
        raise HTTPException(status_code=422, detail="Select one category for this question.")
    return ReportingWindow(window.first_day, window.last_day,
                           window.filters.model_copy(update={"category": next(iter(codes))}))


# Construct a comparable previous interval for period-over-period statistics.
def prior_window(window: ReportingWindow) -> ReportingWindow:
    span = window.last_day - window.first_day + timedelta(days=1)
    if window.first_day.toordinal() <= span.days:
        raise HTTPException(status_code=422, detail="Select a range with a valid preceding period.")
    return ReportingWindow(window.first_day - span, window.first_day - timedelta(days=1), window.filters)


Value = str | float | int | None


@dataclass
class ToolResult:
    columns: tuple[str, ...]
    rows: list[tuple[Value, ...]]
    summary: dict[str, Value] = field(default_factory=dict)
    comparison: ReportingWindow | None = None


def measured(value) -> float | None:
    return round(float(value), 2) if value is not None else None


# Aggregate scoped report counts and status totals for the requested window.
def report_statistics(query, conditions, now) -> ToolResult:
    metrics = management_metrics(query, conditions, now)
    volume = report_volume(query, conditions, limit=MAX_ANALYTICS_ROWS + 1)
    return ToolResult(("Department", "Category", "Status", "Reports"), [
        (row.department, row.category, REPORT_STATUS_LABELS[row.status], row.total) for row in volume
    ], {
        "Reports submitted": metrics.total, "Currently overdue": metrics.overdue,
        "Average hours to first review decision": measured(metrics.review_average),
        "Median hours to first review decision": measured(metrics.review_median),
        "Average hours to verified resolution": measured(metrics.resolution_average),
        "Median hours to verified resolution": measured(metrics.resolution_median),
        "Review timing samples": metrics.review_count, "Resolution timing samples": metrics.resolution_count,
    })


# Summarize each eligible department's work using the same report filters.
def department_workload(query, conditions, now) -> ToolResult:
    department = func.coalesce(Department.name, "Unassigned")
    overdue = func.count().filter(Report.operational_due_at < now)
    rows = query.execute(
        select(
            department, func.count().filter(Report.status != "needs_information"),
            func.count().filter(Report.assignee_id.is_not(None)),
            func.count().filter(Report.status == "needs_information"), overdue,
        )
        .select_from(Report)
        .outerjoin(Department, department_join())
        .where(*conditions, Report.status.not_in(("closed", "rejected")))
        .group_by(Department.id, Department.name)
        .order_by(overdue.desc(), department, Department.id)
        .limit(MAX_ANALYTICS_ROWS + 1)
    ).tuples().all()
    return ToolResult(("Department", "Active", "Assigned", "Waiting", "Overdue"), [tuple(row) for row in rows])


def overdue_reports(query, conditions, now) -> ToolResult:
    due = Report.operational_due_at
    rows = query.execute(
        select(Report.id, func.coalesce(Department.name, "Unassigned"), Report.status, due)
        .select_from(Report)
        .outerjoin(Department, department_join())
        .where(*conditions, due < now)
        .order_by(due, Report.id)
        .limit(MAX_ANALYTICS_ROWS + 1)
    ).all()
    return ToolResult(("Reference", "Department", "Status", "Due (UTC)", "Hours overdue"), [
        (f"BLG-{report_id:06d}", department, REPORT_STATUS_LABELS[status],
         due_at.astimezone(UTC).isoformat(), round((now - due_at).total_seconds() / 3600, 1))
        for report_id, department, status, due_at in rows
    ])


def report_count(query, conditions) -> int:
    return query.execute(select(func.count()).select_from(Report).where(*conditions)).scalar_one()


def category_count(query, conditions):
    label = func.coalesce(ReportCategory.name, Report.category)
    total = func.count()
    return query.execute(
        select(Report.category, label, total)
        .select_from(Report)
        .outerjoin(ReportCategory, category_join())
        .where(*conditions)
        .group_by(Report.category, label)
        .order_by(total.desc(), Report.category)
        .limit(MAX_ANALYTICS_ROWS + 1)
    ).all()


def category_distribution(query, conditions, earlier_conditions, earlier) -> ToolResult:
    total = report_count(query, conditions)
    current = {code: (name, count) for code, name, count in category_count(query, conditions)}
    previous = {code: (name, count) for code, name, count in category_count(query, earlier_conditions)}
    rows = []
    for code in sorted(current.keys() | previous.keys()):
        name, count = current.get(code, (previous[code][0], 0) if code in previous else (code, 0))
        earlier_count = previous.get(code, (name, 0))[1]
        rows.append((name, count, round(count * 100 / total, 1) if total else 0, earlier_count, count - earlier_count))
    rows.sort(key=lambda row: (-row[4], -row[1], row[0]))
    return ToolResult(("Category", "Reports", "Share (%)", "Prior reports", "Change"), rows, comparison=earlier)


# Dispatch only a recognized tool, using its validated window and authorized database query.
def run_tool(query, name: ToolName, window: ReportingWindow, reviewer: StaffUser, now: datetime) -> ToolResult:
    conditions = report_conditions(window, reviewer)
    if name == "report_statistics":
        return report_statistics(query, conditions, now)
    if name == "department_workload":
        return department_workload(query, conditions, now)
    if name == "overdue_reports":
        return overdue_reports(query, conditions, now)
    if name == "geographic_aggregation":
        cells = geographic_counts(query, conditions, limit=MAX_ANALYTICS_ROWS + 1)
        return ToolResult(("South edge", "West edge", "Reports"), [
            (cell["south"], cell["west"], cell["reports"]) for cell in cells
        ])
    if name == "feedback_analysis":
        feedback = feedback_metrics(query, conditions)
        return ToolResult(("Comment topics", "Matches"), list(feedback["themes"].items()), {
            "Feedback responses": feedback["responses"], "Average rating out of five": feedback["average_rating"],
            "Comments": feedback["comments"],
        })
    if name not in ("category_distribution", "date_range_comparison"):
        raise ValueError("No registered analytics tool matches this request.")
    earlier = prior_window(window)
    earlier_conditions = report_conditions(earlier, reviewer)
    if name == "category_distribution":
        return category_distribution(query, conditions, earlier_conditions, earlier)
    current_count, previous_count = report_count(query, conditions), report_count(query, earlier_conditions)
    return ToolResult(("Period", "Reports"), [("Selected", current_count), ("Previous", previous_count)],
                      {"Change in report count": current_count - previous_count}, earlier)
