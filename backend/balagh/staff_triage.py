# Authorized staff analysis requests, individual recommendation decisions and duplicate confirmation routes.
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from balagh.db import find_category
from balagh.jobs import queue_triage
from balagh.models import (
    PRIORITIES,
    DuplicateCandidate,
    DuplicateDecision,
    MunicipalAudit,
    PolicyRule,
    Report,
    ReportEvent,
    ReportRelationship,
    StaffUser,
    TelegramJob,
    TriageAnalysis,
)
from balagh.permissions import can_decide_pilot_suggestions, can_review_pilot_field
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
from balagh.triage.provenance import read_suggestion_provenance
from balagh.triage.review import (
    APPLIED,
    DISMISSED,
    SuggestionKind,
    reviewed_report_version,
    suggestion_decisions,
)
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


# Require that a staff decision targets the current analysis version.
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


def analysis_policy(session: Session, analysis: TriageAnalysis) -> PolicyRule | None:
    if analysis.policy_rule_id is None:
        return None
    return session.get(PolicyRule, analysis.policy_rule_id, with_for_update={"read": True})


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


# Queue a new version of the report analysis while retaining earlier results and staff decisions.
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
    if report.pilot_workflow and not can_decide_pilot_suggestions(reviewer):
        raise HTTPException(status_code=403, detail="A Head or Administrator must review these suggestions.")
    analysis = current_analysis(session, report, analysis_id)
    already_reviewed = session.scalar(
        select(ReportEvent.id).where(ReportEvent.analysis_id == analysis_id)
    )
    decisions = suggestion_decisions(session, [report.id]).get((report.id, analysis_id), {}) if report.pilot_workflow else {}
    policy = analysis_policy(session, analysis)
    if already_reviewed is not None or decisions or not suggestion_is_current(session, report, analysis, policy):
        raise HTTPException(
            status_code=409,
            detail="This suggestion was reviewed or has expired. Refresh the report.",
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


# Validate field-specific staff authority and stale versions before recording a recommendation decision.
@router.post("/{report_id}/triage/{analysis_id}/suggestions/{kind}")
def decide_pilot_suggestion(
    request: Request,
    session: DatabaseSession,
    reviewer: Reviewer,
    report_id: int,
    analysis_id: int,
    kind: SuggestionKind,
    version: VersionForm,
    csrf_token: CsrfForm,
    decision: Annotated[Literal["apply", "dismiss"], Form()],
):
    report = review_report(request, session, reviewer, report_id, version, csrf_token)
    if not report.pilot_workflow or reviewer.role not in ("employee", *REVIEWERS):
        raise HTTPException(status_code=403, detail="This account cannot review pilot suggestions.")
    analysis = current_analysis(session, report, analysis_id)
    policy = analysis_policy(session, analysis)
    if not can_review_pilot_field(reviewer, report, kind, policy.priority if policy else None):
        raise HTTPException(status_code=403, detail="This suggestion requires a Head or Administrator.")
    decisions = suggestion_decisions(session, [report.id]).get((report.id, analysis_id), {})
    bundle_reviewed = session.scalar(select(ReportEvent.id).where(ReportEvent.analysis_id == analysis_id))
    if (bundle_reviewed is not None or kind in decisions or not suggestion_is_current(
        session, report, analysis, policy, expected_version=reviewed_report_version(analysis, decisions),
    )):
        raise HTTPException(status_code=409, detail="This suggestion was reviewed or has expired. Refresh the report.")

    category = None
    if kind == "department":
        previous, suggested = report.department_id, analysis.department_id
    elif kind == "priority":
        previous, suggested = report.priority, policy.priority if policy else None
    else:
        job = session.get_one(TelegramJob, analysis_id)
        provenance = read_suggestion_provenance(job)
        hint = provenance.category_hint if provenance is not None else None
        if hint and provenance.submitted_category == report.category:
            category = find_category(session, report.municipality_id, hint.code, lock=True)
        previous = report.category
        suggested = category.code if category and category.active and category.code != previous else None
    if suggested is None:
        raise HTTPException(status_code=409, detail="This recommendation is no longer available.")

    before = {"value": previous, "report_version": report.version}
    applied = decision == "apply"
    if applied and suggested != previous:
        if kind == "priority":
            report.priority = suggested
        else:
            if report.status not in ("submitted", "under_review") or report.assignee_id is not None:
                raise HTTPException(status_code=409, detail="Review an unassigned report before changing its routing.")
            if kind == "department":
                department = scoped_department(session, reviewer, suggested)
                if reviewer.role == "head" and department.id != reviewer.department_id:
                    raise HTTPException(status_code=403, detail="Choose your own department.")
                session.add(ReportEvent(
                    report_id=report.id, actor_id=reviewer.id, action="routed",
                    previous_department_id=report.department_id, new_department_id=department.id,
                    reason="Department suggestion applied.",
                ))
                report.department_id = department.id
            else:
                if reviewer.role == "head" and category.department_id != reviewer.department_id:
                    raise HTTPException(status_code=403, detail="Choose a category routed to your department.")
                before["provisional_department_id"] = report.provisional_department_id
                before["resolution_target_hours"] = report.resolution_target_hours
                report.category = category.code
                report.provisional_department_id = category.department_id
                report.resolution_target_hours = category.resolution_hours
        report.version += 1
    after = {
        "analysis_id": analysis_id, "suggestion": kind, "recommended_value": suggested,
        "value": suggested if applied else previous, "report_version": report.version,
    }
    if "provisional_department_id" in before:
        after["provisional_department_id"] = report.provisional_department_id
        after["resolution_target_hours"] = report.resolution_target_hours
    session.add(MunicipalAudit(
        municipality_id=report.municipality_id, actor_id=reviewer.id, subject_id=report.id,
        action=APPLIED if applied else DISMISSED, before=before, after=after,
    ))
    session.commit()
    return back_to_report(request, report.id)


# Validate the selected candidate and staff permission before applying or dismissing the relationship.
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
    if report.pilot_workflow:
        decisions = suggestion_decisions(session, [report.id]).get((report.id, analysis_id), {})
        if reviewed_report_version(analysis, decisions) != report.version:
            raise HTTPException(status_code=409, detail="This duplicate analysis is out of date.")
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
