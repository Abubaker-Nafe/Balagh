# Central role policy and report-scope predicates shared by staff pages, actions, exports and evidence access.
from sqlalchemy import and_, false, func

from balagh.models import DEMO_MUNICIPALITY, Report, StaffUser
from balagh.report_workflow import WORK_STATUSES

STAFF_ROLES = ("employee", "head", "admin")


# Look up an action in the centralized role permissions rather than trusting UI visibility.
def staff_can(staff: StaffUser, action: str) -> bool:
    if action == "administer":
        return staff.role == "admin"
    if action in ("route", "close", "audit", "decide_duplicate"):
        return staff.role in ("head", "admin", "reviewer")
    if action == "assign":
        return staff.role in ("head", "admin")
    if action in ("verify_resolution", "confirm_critical", "view_workload"):
        return staff.role in ("head", "admin")
    if action in ("internal_note", "request_reanalysis"):
        return staff.role in STAFF_ROLES
    if action == "search_knowledge":
        return staff.role in STAFF_ROLES
    if action == "view_map":
        return staff.role in STAFF_ROLES or staff.role == "reviewer"
    return False


# Check whether a staff role may decide suggestions for the current report context.
def can_decide_pilot_suggestions(staff: StaffUser) -> bool:
    return staff.role in ("head", "admin")


# Enforce field-specific authority, assignment and priority restrictions on AI recommendations.
def can_review_pilot_field(staff: StaffUser, report: Report, kind: str, suggested_priority: str | None) -> bool:
    if can_decide_pilot_suggestions(staff):
        return True
    return (
        staff.role == "employee" and staff.id == report.assignee_id
        and staff.municipality_id == report.municipality_id and staff.department_id == report.department_id
        and report.status in WORK_STATUSES and kind == "priority"
        and suggested_priority in ("low", "medium") and report.priority in (None, suggested_priority)
    )


# Build SQL predicates enforcing municipality, department or employee assignment for report reads.
def report_scope(staff: StaffUser):
    municipality = Report.municipality_id == staff.municipality_id
    if staff.role == "admin" or (
        staff.role == "reviewer" and staff.municipality_id == DEMO_MUNICIPALITY
    ):
        return municipality
    if staff.department_id is None:
        return false()
    if staff.role == "head":
        return and_(
            municipality,
            func.coalesce(Report.department_id, Report.provisional_department_id)
            == staff.department_id,
        )
    if staff.role == "employee":
        return and_(
            municipality,
            Report.department_id == staff.department_id,
            Report.assignee_id == staff.id,
        )
    return false()
