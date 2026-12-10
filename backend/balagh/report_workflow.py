import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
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
    Report,
    ReportEvent,
    ReportStatus,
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


@dataclass(frozen=True)
class Transition:
    sources: tuple[str, ...]
    target: ReportStatus
    roles: tuple[str, ...]
    label: str
    reason_label: str = ""
    department_required: bool = False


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
    ),
    "return_to_work": Transition(
        ("resolved",), "in_progress", REVIEWERS, "Return to work", "Deficiency reason",
    ),
    "reopen_closed": Transition(
        ("closed",), "in_progress", REVIEWERS, "Reopen verified report", "Correction reason",
    ),
    "approve_reopen": Transition(
        ("resolved",), "in_progress", REVIEWERS, "Approve reopening", "Reason",
    ),
    "decline_reopen": Transition(
        ("resolved",), "resolved", REVIEWERS, "Decline reopening", "Reason to share with the citizen",
    ),
    "administrative_close": Transition(
        ACTIVE_PILOT_STATUSES, "closed", ("admin",), "Close administratively", "Reason"
    ),
}


REOPEN_DECISIONS = ("approve_reopen", "decline_reopen")


def transition_options(
    report: Report, role: str, *, has_reopen_request: bool = False
) -> dict[str, Transition]:
    if not report.pilot_workflow:
        return {}
    return {
        action: rule
        for action, rule in STAFF_TRANSITIONS.items()
        if role in rule.roles
        and report.status in rule.sources
        and (action != "start_work" or report.assignee_id is not None)
        and (action != "reopen_closed" or report.closure_type == "verified")
        and ((action in REOPEN_DECISIONS) == has_reopen_request)
    }


def pending_reopen_request(session: Session, report: Report) -> ReportEvent | None:
    if not report.pilot_workflow or report.status != "resolved":
        return None
    latest = session.scalar(select(ReportEvent).where(
        ReportEvent.report_id == report.id,
        ReportEvent.action.in_(("reopen_requested", "reopen_approved", "reopen_declined")),
    ).order_by(ReportEvent.id.desc()).limit(1))
    return latest if latest and latest.action == "reopen_requested" else None


def queue_citizen_notice(session: Session, report: Report, event_key: str, message: str) -> None:
    citizen = session.get(CitizenAccount, report.citizen_id) if report.citizen_id else None
    if citizen is not None and not citizen.blocked:
        queue_message(session, citizen.telegram_user_id, event_key, message, report_id=report.id)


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


def reply_to_information(
    session: Session,
    chat_id: int,
    event_key: str,
    message: str,
    now: datetime,
) -> None:
    parsed = re.fullmatch(
        r"/reply\s+BLG-([0-9]{1,18})\s+([0-9]{1,18})\s+(.+)", message, re.DOTALL
    )
    if parsed is None or len(parsed[3].strip()) > 1000 or "\x00" in message:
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
            Report.status == "needs_information",
            Report.information_due_at > now,
        )
        .with_for_update()
    )
    request = pending_information(session, report.id) if report else None
    if request is None or request.id != int(parsed[2]):
        queue_message(
            session, chat_id, event_key, "لا يوجد طلب معلومات متاح لهذا البلاغ."
        )
        return
    response = parsed[3].strip()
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
