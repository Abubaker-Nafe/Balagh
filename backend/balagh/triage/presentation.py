# Convert stored analysis, processing state and provenance into the staff report's triage display.
from pydantic import ValidationError
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from balagh.db import find_category
from balagh.models import (
    DuplicateCandidate,
    DuplicateDecision,
    PolicyRule,
    Report,
    ReportEvent,
    StaffUser,
    TelegramJob,
    TriageAnalysis,
)
from balagh.permissions import (
    can_decide_pilot_suggestions,
    can_review_pilot_field,
    report_scope,
    staff_can,
)
from balagh.triage.checkpoints import read_progress
from balagh.triage.provenance import find_category_hint, read_suggestion_provenance
from balagh.triage.review import reviewed_report_version, suggestion_decisions
from balagh.triage.store import (
    duplicate_eligibility,
    latest_triage_job,
    suggestion_is_current,
)
from balagh.triage.workflow import OBSERVATIONS

STAGE_LABELS = {
    "evidence": "Evidence extraction",
    "priority": "Priority rules",
    "lexical_duplicates": "Location and text matching",
    "semantic_duplicates": "Semantic duplicate matching",
}


def referenced_observations(observations: list[dict], indexes: list[int]) -> list[dict]:
    return [observations[index] for index in indexes if 0 <= index < len(observations)]


def critical_escalation_ids(session: Session, reports: list[Report]) -> set[int]:
    official = {report.id for report in reports if report.priority == "critical"}
    pending_ids = [
        report.id
        for report in reports
        if report.pilot_workflow and report.id not in official
    ]
    if not pending_ids:
        return official
    latest = (
        select(TelegramJob.report_id, func.max(TelegramJob.id).label("job_id"))
        .where(TelegramJob.kind == "triage", TelegramJob.report_id.in_(pending_ids))
        .group_by(TelegramJob.report_id)
        .subquery()
    )
    decided = (
        select(ReportEvent.id)
        .where(ReportEvent.analysis_id == TriageAnalysis.job_id)
        .exists()
    )
    rows = session.execute(
        select(Report, TriageAnalysis, PolicyRule)
        .join(latest, latest.c.report_id == Report.id)
        .join(TelegramJob, TelegramJob.id == latest.c.job_id)
        .join(TriageAnalysis, TriageAnalysis.job_id == latest.c.job_id)
        .join(PolicyRule, PolicyRule.id == TriageAnalysis.policy_rule_id)
        .where(TelegramJob.state == "sent", PolicyRule.priority == "critical", ~decided)
    ).all()
    reviews = suggestion_decisions(session, [report.id for report, _, _ in rows])
    for report, analysis, policy in rows:
        fields = reviews.get((report.id, analysis.job_id), {})
        if "priority" not in fields and suggestion_is_current(
            session, report, analysis, policy, lock_mapping=False,
            expected_version=reviewed_report_version(analysis, fields),
        ):
            official.add(report.id)
    return official


def triage_context(session: Session, report: Report, staff: StaffUser) -> dict:
    job = latest_triage_job(session, report.id)
    analysis = (
        session.get(TriageAnalysis, job.id) if job and job.state == "sent" else None
    )
    other_report_id = case(
        (
            DuplicateDecision.first_report_id == report.id,
            DuplicateDecision.second_report_id,
        ),
        else_=DuplicateDecision.first_report_id,
    )
    decisions = session.execute(
        select(DuplicateDecision, Report, StaffUser.username)
        .join(Report, Report.id == other_report_id)
        .join(StaffUser, StaffUser.id == DuplicateDecision.actor_id)
        .where(
            or_(
                DuplicateDecision.first_report_id == report.id,
                DuplicateDecision.second_report_id == report.id,
            ),
            report_scope(staff),
        )
        .order_by(DuplicateDecision.created_at.desc())
    ).all()
    progress = read_progress(job) if job else None
    reviews = suggestion_decisions(session, [report.id]) if report.pilot_workflow and job else {}
    context = {
        "job": job,
        "analysis": analysis,
        "duplicates": decisions,
        "suggestion_history": {analysis_id: fields for (_, analysis_id), fields in reviews.items()},
        "stages": [
            (label, progress.stages[name])
            for name, label in STAGE_LABELS.items()
            if progress and name in progress.stages
        ],
    }
    if job and job.payload.get("previous_job_id") is not None:
        context["previous_analyses"] = session.execute(
            select(TelegramJob, TriageAnalysis, ReportEvent)
            .outerjoin(TriageAnalysis, TriageAnalysis.job_id == TelegramJob.id)
            .outerjoin(ReportEvent, ReportEvent.analysis_id == TriageAnalysis.job_id)
            .where(
                TelegramJob.report_id == report.id,
                TelegramJob.kind == "triage",
                TelegramJob.id < job.id,
            )
            .order_by(TelegramJob.id.desc())
        ).all()
    if analysis is None:
        return context

    policy = (
        session.get(PolicyRule, analysis.policy_rule_id)
        if analysis.policy_rule_id
        else None
    )
    decision = session.scalar(
        select(ReportEvent).where(ReportEvent.analysis_id == analysis.job_id)
    )
    decided_ids = [match.id for _, match, _ in decisions]
    candidates = session.execute(
        select(DuplicateCandidate, Report)
        .join(Report, Report.id == DuplicateCandidate.matched_report_id)
        .where(
            DuplicateCandidate.analysis_id == analysis.job_id,
            report_scope(staff),
            Report.id.not_in(decided_ids),
            duplicate_eligibility(report),
        )
        .order_by(DuplicateCandidate.score.desc(), Report.id.desc())
    ).all()
    observation_groups = {}
    for observation in analysis.observations:
        key = observation["source"], observation.get("photo_position")
        observation_groups.setdefault(key, []).append(observation)
    provenance = read_suggestion_provenance(job)
    fields = reviews.get((report.id, analysis.job_id), {})
    expected_version = reviewed_report_version(analysis, fields)
    current = decision is None and suggestion_is_current(
        session, report, analysis, policy, lock_mapping=False, expected_version=expected_version,
    )
    category_advice = None
    category_hint = provenance.category_hint if provenance else None
    if report.pilot_workflow and current:
        if provenance is None:
            try:
                category_hint = find_category_hint(
                    OBSERVATIONS.validate_python(analysis.observations), report.category,
                )
            except ValidationError:
                category_hint = None
        if category_hint:
            category = find_category(session, report.municipality_id, category_hint.code)
            if category and category.active:
                category_advice = category
    pilot_critical = (
        report.pilot_workflow and policy is not None and policy.priority == "critical"
    )
    routing_available = report.status in ("submitted", "under_review") and report.assignee_id is None
    category_reviewable = bool(category_advice and provenance and provenance.category_hint)
    available_fields = {
        kind for kind, available in (
            ("department", analysis.department_id is not None),
            ("priority", policy is not None),
            ("category", category_reviewable),
        ) if available
    }
    pending_fields = available_fields.difference(fields) if current else set()
    context.update(
        policy=analysis.policy_snapshot or policy,
        decision=decision,
        candidates=candidates,
        current=current,
        field_decisions=fields,
        pending_fields=pending_fields,
        reviewable_fields={
            kind for kind in pending_fields
            if can_review_pilot_field(staff, report, kind, policy.priority if policy else None)
        },
        observation_groups=observation_groups,
        provenance=provenance,
        priority_evidence=referenced_observations(
            analysis.observations, provenance.priority_observations,
        ) if provenance else [],
        category_advice=category_advice,
        category_evidence=referenced_observations(
            analysis.observations, category_hint.observations,
        ) if provenance and category_advice and category_hint else [],
        can_review=not report.pilot_workflow or can_decide_pilot_suggestions(staff),
        can_apply_department=analysis.department_id is not None and (
            analysis.department_id == report.department_id
            or (routing_available and (staff.role != "head" or analysis.department_id == staff.department_id))
        ),
        can_apply_category=bool(
            category_advice and routing_available
            and (staff.role != "head" or category_advice.department_id == staff.department_id)
        ),
        can_review_duplicates=not report.pilot_workflow or (
            can_decide_pilot_suggestions(staff) and expected_version == report.version
        ),
        critical_escalation=current
        and pilot_critical
        and "priority" not in fields
        and staff_can(staff, "confirm_critical"),
        can_apply=(
            (analysis.department_id is not None or analysis.policy_rule_id is not None)
            and (
                staff_can(staff, "route")
                or analysis.department_id in (None, report.department_id)
            )
        ),
    )
    return context
