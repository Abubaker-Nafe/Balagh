from sqlalchemy import and_, false, func

from balagh.models import DEMO_MUNICIPALITY, Report, StaffUser

STAFF_ROLES = ("employee", "head", "admin")


def staff_can(staff: StaffUser, action: str) -> bool:
    if action == "administer":
        return staff.role == "admin"
    if action in ("route", "close", "audit", "decide_duplicate"):
        return staff.role in ("head", "admin", "reviewer")
    if action == "assign":
        return staff.role in ("head", "admin")
    if action in ("verify_resolution", "confirm_critical", "request_reanalysis", "view_workload"):
        return staff.role in ("head", "admin")
    if action == "internal_note":
        return staff.role in STAFF_ROLES
    if action == "search_knowledge":
        return staff.role in STAFF_ROLES
    if action == "view_map":
        return staff.role in STAFF_ROLES or staff.role == "reviewer"
    return False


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
