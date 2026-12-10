from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from balagh.jobs import queue_triage
from balagh.models import (
    PRIORITIES,
    DuplicateCandidate,
    DuplicateDecision,
    PolicyRule,
    Report,
    ReportEvent,
    ReportRelationship,
    StaffUser,
    TelegramJob,
    TriageAnalysis,
)
from balagh.permissions import staff_can
from balagh.report_workflow import REVIEWERS, record_transition
from balagh.staff import (
    DatabaseSession,
    Reviewer,
    require_action,
    scoped_department,
    scoped_report,
    verify_csrf,
)
from balagh.triage.duplicates import separate_after_resolution
from balagh.triage.store import latest_triage_job, suggestion_is_current

router = APIRouter(prefix="/staff/reports")
VersionForm = Annotated[int, Form(gt=0)]
CsrfForm = Annotated[str, Form()]


def review_report(
    request: Request,
    session: Session,
    reviewer: StaffUser,
    report_id: int,
    version: int,
    csrf_token: str,
) -> Report:
    verify_csrf(request, csrf_token)
    report = scoped_report(session, reviewer, report_id, lock=True)
    if report.version != version:
        raise HTTPException(
            status_code=409, detail="The report changed. Refresh before reviewing."
        )
    return report


def current_analysis(
    session: Session, report: Report, analysis_id: int
) -> TriageAnalysis:
    job = latest_triage_job(session, report.id)
    if job is None or job.id != analysis_id or job.state != "sent":
        raise HTTPException(
            status_code=409,
            detail="This analysis is no longer current. Refresh the report.",
        )
    return session.get_one(TriageAnalysis, analysis_id)


def back_to_report(request: Request, report_id: int) -> RedirectResponse:
    return RedirectResponse(
        request.url_for("report_detail", report_id=report_id).path, status_code=303
    )


@router.post("/{report_id}/triage/run")
def run_analysis(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    version: VersionForm,
    csrf_token: CsrfForm,
):
    report = review_report(request, session, reviewer, report_id, version, csrf_token)
    job = latest_triage_job(session, report.id)
    if job is not None:
        raise HTTPException(
            status_code=409, detail="Triage is already recorded for this report."
        )
    queue_triage(session, report.id)
    session.commit()
    return back_to_report(request, report_id)


@router.post("/{report_id}/triage/{job_id}/reanalyze")
def request_reanalysis(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    job_id: int,
    version: VersionForm,
    csrf_token: CsrfForm,
):
    require_action(reviewer, "request_reanalysis")
    report = review_report(request, session, reviewer, report_id, version, csrf_token)
    latest = latest_triage_job(session, report.id)
    if latest is None or latest.id != job_id or latest.state not in ("sent", "failed"):
        raise HTTPException(
            status_code=409,
            detail="Wait for the current analysis or refresh the report.",
        )
    analysis_version = (
        session.scalar(
            select(func.count())
            .select_from(TelegramJob)
            .where(
                TelegramJob.report_id == report.id,
                TelegramJob.kind == "triage",
            )
        )
        + 1
    )
    queue_triage(
        session,
        report.id,
        payload={
            "analysis_version": analysis_version,
            "previous_job_id": latest.id,
            "requested_by": reviewer.id,
        },
    )
    session.add(
        ReportEvent(
            report_id=report.id,
            actor_id=reviewer.id,
            action="triage_reanalysis_requested",
            reason=f"Requested analysis version {analysis_version}.",
        )
    )
    session.commit()
    return back_to_report(request, report.id)


@router.post("/{report_id}/triage/{analysis_id}/decision")
def decide_suggestion(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    analysis_id: int,
    version: VersionForm,
    csrf_token: CsrfForm,
    decision: Annotated[Literal["accept", "edit", "dismiss"], Form()],
    department_id: Annotated[int | None, Form(gt=0)] = None,
    priority: Annotated[str | None, Form(max_length=16)] = None,
):
    report = review_report(request, session, reviewer, report_id, version, csrf_token)
    analysis = current_analysis(session, report, analysis_id)
    already_reviewed = session.scalar(
        select(ReportEvent.id).where(ReportEvent.analysis_id == analysis_id)
    )
    policy = (
        session.get(PolicyRule, analysis.policy_rule_id, with_for_update={"read": True})
        if analysis.policy_rule_id
        else None
    )
    if already_reviewed is not None or not suggestion_is_current(
        session, report, analysis, policy
    ):
        raise HTTPException(
            status_code=409,
            detail="This suggestion was reviewed or has expired. Refresh the report.",
        )

    if (
        report.pilot_workflow
        and not staff_can(reviewer, "confirm_critical")
        and (
            (policy is not None and policy.priority == "critical")
            or (decision == "edit" and priority == "critical")
        )
    ):
        raise HTTPException(
            status_code=403,
            detail="A Head or Administrator must review Critical priority.",
        )

    new_department = report.department_id
    new_priority = report.priority
    if decision == "accept":
        if analysis.department_id is None and policy is None:
            raise HTTPException(status_code=409, detail="No recommendation to apply.")
        if analysis.department_id is not None:
            new_department = scoped_department(
                session, reviewer, analysis.department_id
            ).id
        if policy is not None:
            new_priority = policy.priority
    elif decision == "edit":
        require_action(reviewer, "route")
        if department_id is None and not priority:
            raise HTTPException(
                status_code=422, detail="Choose a department or priority."
            )
        if department_id is not None:
            new_department = scoped_department(session, reviewer, department_id).id
        if priority:
            if priority not in PRIORITIES:
                raise HTTPException(status_code=422, detail="Choose a valid priority.")
            new_priority = priority

    route_changed = report.department_id != new_department
    if route_changed:
        require_action(reviewer, "route")
        if report.pilot_workflow and report.status not in ("submitted", "under_review"):
            raise HTTPException(
                status_code=409, detail="Routing changes require a report under review."
            )
        if reviewer.role == "head" and new_department != reviewer.department_id:
            raise HTTPException(status_code=403, detail="Choose your own department.")
    action = {
        "accept": "triage_accepted",
        "edit": "triage_edited",
        "dismiss": "triage_dismissed",
    }[decision]
    session.add(
        ReportEvent(
            report_id=report.id,
            analysis_id=analysis_id,
            actor_id=reviewer.id,
            action=action,
            previous_department_id=report.department_id,
            new_department_id=new_department,
            previous_priority=report.priority,
            new_priority=new_priority,
            previous_assignee_id=report.assignee_id,
            new_assignee_id=None if route_changed else report.assignee_id,
        )
    )
    if (report.department_id, report.priority) != (new_department, new_priority):
        report.department_id = new_department
        report.priority = new_priority
        if route_changed:
            report.assignee_id = None
        report.version += 1
    session.commit()
    return back_to_report(request, report_id)


@router.post("/{report_id}/triage/{analysis_id}/duplicates/{matched_id}")
def decide_duplicate(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    analysis_id: int,
    matched_id: int,
    version: VersionForm,
    csrf_token: CsrfForm,
    outcome: Annotated[Literal["linked", "dismissed"], Form()],
):
    require_action(reviewer, "decide_duplicate")
    report = review_report(request, session, reviewer, report_id, version, csrf_token)
    if report.pilot_workflow and reviewer.role not in REVIEWERS:
        raise HTTPException(
            status_code=403, detail="Only a Head or Admin can review pilot duplicates."
        )
    analysis = current_analysis(session, report, analysis_id)
    candidate = session.get(DuplicateCandidate, (analysis_id, matched_id))
    if candidate is None:
        raise HTTPException(status_code=404, detail="Duplicate candidate not found.")
    match = scoped_report(session, reviewer, matched_id)
    closes_duplicate = report.pilot_workflow and outcome == "linked"
    if report.pilot_workflow and analysis.report_version != report.version:
        raise HTTPException(
            status_code=409, detail="This duplicate analysis is out of date."
        )
    if closes_duplicate:
        if report.status != "under_review":
            raise HTTPException(
                status_code=409, detail="Start review before closing a duplicate."
            )
        if (match.created_at, match.id) >= (report.created_at, report.id):
            raise HTTPException(
                status_code=409, detail="Choose an earlier primary report."
            )
        # Lock the earlier report second so concurrent confirmations cannot form a cycle.
        session.refresh(match, with_for_update=True)
        match = scoped_report(session, reviewer, matched_id)
        if (
            match.status == "rejected"
            or session.get(ReportRelationship, match.id) is not None
        ):
            raise HTTPException(
                status_code=409, detail="The earlier report cannot be the primary."
            )
        if (
            session.scalar(
                select(ReportRelationship.secondary_report_id)
                .where(ReportRelationship.primary_report_id == report.id)
                .limit(1)
            )
            is not None
        ):
            raise HTTPException(
                status_code=409, detail="This report is already a primary report."
            )
    if separate_after_resolution(match, report):
        raise HTTPException(
            status_code=409,
            detail="The earlier report was closed or repaired before this report was submitted.",
        )

    first_id, second_id = sorted((report.id, match.id))
    statement = (
        insert(DuplicateDecision)
        .values(
            first_report_id=first_id,
            second_report_id=second_id,
            analysis_id=analysis_id,
            outcome=outcome,
            actor_id=reviewer.id,
        )
        .on_conflict_do_nothing(index_elements=["first_report_id", "second_report_id"])
    )
    if session.scalar(statement.returning(DuplicateDecision.first_report_id)) is None:
        raise HTTPException(
            status_code=409,
            detail="This duplicate candidate has already been reviewed.",
        )
    if closes_duplicate:
        session.add(
            ReportRelationship(
                secondary_report_id=report.id,
                primary_report_id=match.id,
                analysis_id=analysis_id,
                actor_id=reviewer.id,
            )
        )
        record_transition(
            session,
            report,
            "closed",
            datetime.now(UTC),
            actor_id=reviewer.id,
            action="duplicate_confirmed",
            reason="Confirmed as a duplicate of an existing report.",
            closure_type="duplicate_linked",
        )
    session.commit()
    return back_to_report(request, report_id)
