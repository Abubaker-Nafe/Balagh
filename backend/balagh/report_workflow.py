# Pilot status transitions, citizen notices, information requests, work questions and reopening rules.
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from balagh.jobs import queue_message, queue_triage
from balagh.location import (
    LOCATION_QUESTION,
    MAX_WRITTEN_LOCATION_LENGTH,
    usable_written_location,
)
from balagh.models import (
    DEMO_MUNICIPALITY,
    CitizenAccount,
    Department,
    Report,
    ReportEvent,
    ReportRelationship,
    ReportStatus,
    StaffUser,
)

PUBLIC_STATUS = {
    "open": "مفتوح",
    "submitted": "تم الإرسال",
    "under_review": "قيد المراجعة",
    "needs_information": "بانتظار معلومات",
    "accepted": "مقبول",
    "in_progress": "قيد العمل",
    "resolved": "تم الحل وبانتظار التحقق",
    "rejected": "مرفوض",
    "closed": "مغلق",
}
ACTIVE_PILOT_STATUSES = (
    "submitted",
    "under_review",
    "needs_information",
    "accepted",
    "in_progress",
    "resolved",
)
REVIEWERS = ("head", "admin")
WORK_STATUSES = ("accepted", "in_progress")


@dataclass(frozen=True)
class Transition:
    sources: tuple[str, ...]
    target: ReportStatus
    roles: tuple[str, ...]
    label: str
    reason_label: str = ""
    department_required: bool = False
    closure_type: str | None = None


STAFF_TRANSITIONS = {
    "review": Transition(("submitted",), "under_review", REVIEWERS, "Start review"),
    "accept": Transition(
        ("under_review",),
        "accepted",
        REVIEWERS,
        "Accept report",
        department_required=True,
    ),
    "request_information": Transition(
        ("submitted", "under_review"),
        "needs_information",
        REVIEWERS,
        "Request information",
        "Question for the citizen",
    ),
    "reject": Transition(
        ("under_review",),
        "rejected",
        REVIEWERS,
        "Reject report",
        "Reason to share with the citizen",
    ),
    "reopen_rejected": Transition(
        ("rejected",), "under_review", ("admin",), "Reopen for review", "Reason"
    ),
    "start_work": Transition(
        ("accepted",), "in_progress", ("employee", *REVIEWERS), "Start work"
    ),
    "resolve": Transition(
        ("in_progress",), "resolved", ("employee", *REVIEWERS),
        "Mark resolved", "Resolution summary to share with the citizen",
    ),
    "verify_resolution": Transition(
        ("resolved",), "closed", REVIEWERS, "Verify and close", "Verification outcome",
        closure_type="verified",
    ),
    "return_to_work": Transition(
        ("resolved",), "in_progress", REVIEWERS, "Return to work", "Deficiency reason",
    ),
    "reopen_closed": Transition(
        ("closed",), "in_progress", REVIEWERS, "Correct closure and return to work", "Correction reason",
    ),
    "approve_reopen": Transition(
        ("resolved",), "in_progress", REVIEWERS, "Approve reopening", "Reason",
    ),
    "decline_reopen": Transition(
        ("resolved",), "resolved", REVIEWERS, "Decline reopening", "Reason to share with the citizen",
    ),
    "administrative_close": Transition(
        ACTIVE_PILOT_STATUSES, "closed", ("admin",), "Close administratively", "Reason",
        closure_type="administrative",
    ),
}


REOPEN_DECISIONS = ("approve_reopen", "decline_reopen")
PILOT_STATUS_EDGES = frozenset(
    (source, rule.target, rule.closure_type)
    for rule in STAFF_TRANSITIONS.values()
    for source in rule.sources
    if source != rule.target
) | {
    ("needs_information", "submitted", None),
    ("needs_information", "closed", "no_response"),
    ("under_review", "closed", "duplicate_linked"),
}


# Check current state, staff role and assignment rules before allowing a workflow action.
def pilot_transition_allowed(report: Report, target: ReportStatus, closure_type: str | None) -> bool:
    edge = (report.status, target, closure_type)
    if not report.pilot_workflow or edge not in PILOT_STATUS_EDGES:
        return False
    if edge == ("submitted", "under_review", None):
        if report.location_kind == "pin":
            return report.latitude is not None and report.longitude is not None
        return report.location_kind == "written" and usable_written_location(report.written_location or "")
    if target == "in_progress" and report.status in ("accepted", "closed"):
        if report.department_id is None or report.assignee_id is None:
            return False
        if report.status == "closed":
            return (
                report.closure_type in ("verified", "administrative", "no_response")
                and report.resolution_due_at is not None
            )
    return True


# Determine whether an eligible closed assignment can safely return to work.
def can_correct_closure(session: Session, report: Report, *, lock: bool = False) -> bool:
    if report.status != "closed" or not pilot_transition_allowed(report, "in_progress", None):
        return False
    assignee = (
        select(StaffUser.id)
        .join(Department, Department.id == StaffUser.department_id)
        .where(
            StaffUser.id == report.assignee_id,
            StaffUser.role == "employee",
            StaffUser.active.is_(True),
            StaffUser.department_id == report.department_id,
            StaffUser.municipality_id == report.municipality_id,
            Department.municipality_id == report.municipality_id,
            ~select(ReportRelationship.secondary_report_id).where(
                ReportRelationship.secondary_report_id == report.id,
            ).exists(),
        )
    )
    if lock:
        assignee = assignee.with_for_update(read=True, of=StaffUser)
    return session.scalar(assignee) is not None


# Expose only the transitions valid for the current report and staff member.
def transition_options(
    report: Report, role: str, *, has_reopen_request: bool = False, closure_correctable: bool = False,
) -> dict[str, Transition]:
    if not report.pilot_workflow:
        return {}
    return {
        action: rule
        for action, rule in STAFF_TRANSITIONS.items()
        if role in rule.roles
        and report.status in rule.sources
        and (action != "reopen_closed" or closure_correctable)
        and (action == "decline_reopen" or pilot_transition_allowed(report, rule.target, rule.closure_type))
        and (action == "administrative_close" or (action in REOPEN_DECISIONS) == has_reopen_request)
    }


def pending_reopen_request(session: Session, report: Report) -> ReportEvent | None:
    if not report.pilot_workflow or report.status != "resolved":
        return None
    latest = session.scalar(select(ReportEvent).where(
        ReportEvent.report_id == report.id,
        ReportEvent.created_at >= report.status_changed_at,
        ReportEvent.action.in_(("reopen_requested", "reopen_approved", "reopen_declined")),
    ).order_by(ReportEvent.id.desc()).limit(1))
    return latest if latest and latest.action == "reopen_requested" else None


def queue_citizen_notice(session: Session, report: Report, event_key: str, message: str) -> None:
    citizen = session.get(CitizenAccount, report.citizen_id) if report.citizen_id else None
    if citizen is not None and not citizen.blocked:
        queue_message(session, citizen.telegram_user_id, event_key, message, report_id=report.id)


# Record an eligible citizen reopening request for a reviewer decision.
def request_reopening(
    session: Session, report: Report, citizen_id: int, reason: str, now: datetime,
) -> bool:
    if (
        report.citizen_id != citizen_id
        or not report.pilot_workflow
        or report.status != "resolved"
        or pending_reopen_request(session, report) is not None
    ):
        return False
    report.version += 1
    session.add(ReportEvent(
        report_id=report.id, actor_citizen_id=citizen_id, action="reopen_requested",
        reason=reason, created_at=now,
    ))
    return True


def reopen_from_telegram(
    session: Session, chat_id: int, event_key: str, message: str, now: datetime,
) -> None:
    match = re.fullmatch(r"/reopen\s+BLG-([0-9]{1,18})\s+(.+)", message, re.DOTALL)
    if match is None or len(match[2]) > 250 or "\x00" in message:
        queue_message(session, chat_id, event_key, "استخدم /reopen ثم رقم البلاغ وسبب الطلب.")
        return
    report = session.scalar(select(Report).where(
        Report.id == int(match[1]), Report.citizen_id == chat_id,
        Report.municipality_id == DEMO_MUNICIPALITY,
    ).with_for_update())
    requested = report is not None and request_reopening(session, report, chat_id, match[2], now)
    queue_message(
        session, chat_id, event_key,
        "أُرسل طلب إعادة فتح البلاغ إلى البلدية." if requested else "لا يمكن إرسال طلب لهذا البلاغ حالياً.",
    )


def pending_information(session: Session, report_id: int) -> ReportEvent | None:
    return session.scalar(
        select(ReportEvent)
        .where(
            ReportEvent.report_id == report_id,
            ReportEvent.action.in_(("info_requested", "location_requested")),
        )
        .order_by(ReportEvent.id.desc())
        .limit(1)
    )


def reply_instructions(report: Report, request: ReportEvent) -> str:
    return f"المطلوب: {request.reason}\nللرد أرسل:\n/reply {report.reference} {request.id} ثم اكتب ردّك"


# Find the currently unanswered work question if the assignment and deadline still permit a reply.
def pending_work_question(session: Session, report: Report, now: datetime, wait: timedelta) -> ReportEvent | None:
    if not report.pilot_workflow or report.status not in WORK_STATUSES or report.assignee_id is None:
        return None
    event = session.scalar(
        select(ReportEvent).where(
            ReportEvent.report_id == report.id,
            or_(
                ReportEvent.action.in_(("work_question_asked", "work_question_answered", "assigned")),
                ReportEvent.new_status.not_in(WORK_STATUSES),
            ),
        ).order_by(ReportEvent.id.desc()).limit(1)
    )
    if (
        event is not None and event.action == "work_question_asked"
        and event.actor_id == report.assignee_id and now < event.created_at + wait
    ):
        return event
    return None


def ask_work_question(session: Session, report: Report, employee: StaffUser, reason: str, now: datetime, wait: timedelta) -> None:
    if (
        not report.pilot_workflow or report.status not in WORK_STATUSES
        or report.citizen_id is None or report.assignee_id != employee.id
    ):
        raise HTTPException(status_code=409, detail="Work questions require a current assignment.")
    if pending_work_question(session, report, now, wait) is not None:
        raise HTTPException(status_code=409, detail="The citizen already has an open work question.")
    citizen = session.get(CitizenAccount, report.citizen_id)
    if citizen is None or citizen.blocked:
        raise HTTPException(status_code=409, detail="Telegram contact is unavailable for this report.")
    report.version += 1
    event = ReportEvent(
        report_id=report.id, actor_id=employee.id, action="work_question_asked", reason=reason, created_at=now,
    )
    session.add(event)
    session.flush()
    queue_citizen_notice(
        session, report, f"status:{event.id}",
        f"سؤال من فريق العمل بشأن البلاغ {report.reference}.\n{reply_instructions(report, event)}",
    )


# Record the old and new status, audit actor, timing changes and associated citizen notification.
def record_transition(
    session: Session,
    report: Report,
    status: ReportStatus,
    now: datetime,
    *,
    actor_id: int | None = None,
    actor_citizen_id: int | None = None,
    action: str = "status_changed",
    reason: str | None = None,
    closure_type: str | None = None,
) -> ReportEvent:
    if not pilot_transition_allowed(report, status, closure_type):
        raise HTTPException(status_code=409, detail="This report status transition is unavailable.")
    if report.status == "closed" and not can_correct_closure(session, report, lock=True):
        raise HTTPException(status_code=409, detail="This closure cannot be corrected with the current assignment.")
    event = ReportEvent(
        report_id=report.id,
        actor_id=actor_id,
        actor_citizen_id=actor_citizen_id,
        action=action,
        previous_status=report.status,
        new_status=status,
        reason=reason,
        closure_type=closure_type,
        created_at=now,
    )
    session.add(event)
    if (report.status, status) != ("submitted", "under_review"):
        report.version += 1
    report.status = status
    report.status_changed_at = now
    report.status_version += 1
    report.closed_at = now if status == "closed" else None
    report.closure_type = closure_type
    if status != "needs_information":
        report.information_due_at = None

    session.flush()
    notice = f"تحديث البلاغ {report.reference}: {PUBLIC_STATUS[status]}."
    if action == "info_requested":
        notice += f"\n{reply_instructions(report, event)}"
    elif action == "info_provided":
        notice += "\nاستلمنا معلوماتك وأُعيد البلاغ إلى قائمة المراجعة."
    elif status == "rejected":
        notice += f"\nالسبب: {reason}"
    elif action == "resolution_submitted":
        notice += f"\n{reason}\nلطلب إعادة فتح البلاغ أرسل:\n/reopen {report.reference} ثم اكتب السبب."
    elif closure_type == "no_response":
        notice += "\nأُغلق البلاغ بسبب عدم استلام المعلومات المطلوبة."
    elif closure_type == "duplicate_linked":
        notice += "\nأُغلق هذا البلاغ لأنه يصف مشكلة أُبلغ عنها مسبقاً."
    queue_citizen_notice(session, report, f"status:{event.id}", notice)
    return event


# Validate the report owner and request number, save the citizen reply and resume review when appropriate.
def reply_to_information(
    session: Session,
    chat_id: int,
    event_key: str,
    message: str,
    now: datetime,
    wait: timedelta,
) -> None:
    parsed = re.fullmatch(
        r"/reply\s+BLG-([0-9]{1,18})\s+([0-9]{1,18})\s+(.+)", message, re.DOTALL
    )
    if parsed is None or not 0 < len(parsed[3].strip()) <= 1000 or "\x00" in message:
        queue_message(
            session, chat_id, event_key, "استخدم صيغة الرد الواردة في طلب المعلومات."
        )
        return
    report = session.scalar(
        select(Report)
        .where(
            Report.id == int(parsed[1]),
            Report.citizen_id == chat_id,
            Report.municipality_id == DEMO_MUNICIPALITY,
            Report.pilot_workflow.is_(True),
        )
        .with_for_update()
    )
    response = parsed[3].strip()
    work_question = pending_work_question(session, report, now, wait) if report is not None else None
    if work_question is not None and work_question.id == int(parsed[2]):
        event = ReportEvent(
            report_id=report.id, actor_citizen_id=chat_id, action="work_question_answered",
            reason=response, created_at=now,
        )
        session.add(event)
        session.flush()
        queue_citizen_notice(session, report, f"status:{event.id}", f"استلم فريق العمل ردك بشأن البلاغ {report.reference}.")
        return
    request = pending_information(session, report.id) if (
        report is not None and report.status == "needs_information"
        and report.information_due_at is not None and report.information_due_at > now
    ) else None
    if request is None or request.id != int(parsed[2]):
        queue_message(
            session, chat_id, event_key, "لا يوجد طلب معلومات متاح لهذا البلاغ."
        )
        return
    if request.action == "location_requested":
        if len(response) > MAX_WRITTEN_LOCATION_LENGTH or not usable_written_location(
            response
        ):
            queue_message(session, chat_id, event_key, LOCATION_QUESTION)
            return
        report.written_location = response
        report.location_kind = "written"
        queue_triage(session, report.id)
    if report.review_due_at is not None:
        report.review_due_at += now - request.created_at
    record_transition(
        session,
        report,
        "submitted",
        now,
        actor_citizen_id=chat_id,
        action="info_provided",
        reason=response,
    )


# Process the next elapsed information deadline using the normal workflow transition.
def expire_next_information_request(session: Session, now: datetime) -> bool:
    report = session.scalar(
        select(Report)
        .where(Report.status == "needs_information", Report.information_due_at <= now)
        .order_by(Report.information_due_at, Report.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if report is None:
        return False
    record_transition(
        session,
        report,
        "closed",
        now,
        action="auto_closed",
        reason="Information request deadline elapsed.",
        closure_type="no_response",
    )
    return True
