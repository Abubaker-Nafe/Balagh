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
from balagh.permissions import report_scope, staff_can
from balagh.triage.checkpoints import read_progress
from balagh.triage.store import (
    duplicate_eligibility,
    latest_triage_job,
    suggestion_is_current,
)

STAGE_LABELS = {
    "evidence": "Evidence extraction",
    "priority": "Priority rules",
    "lexical_duplicates": "Location and text matching",
    "semantic_duplicates": "Semantic duplicate matching",
}
FACT_CATEGORIES = {"water_leak": "water", "road_damage": "roads"}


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
    )
    return official | {
        report.id
        for report, analysis, policy in rows
        if suggestion_is_current(session, report, analysis, policy, lock_mapping=False)
    }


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
    context = {
        "job": job,
        "analysis": analysis,
        "duplicates": decisions,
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
    description_assessments = {}
    for observation in analysis.observations:
        key = observation["source"], observation.get("photo_position")
        observation_groups.setdefault(key, []).append(observation)
        if key[0] == "description":
            category_code = FACT_CATEGORIES.get(observation["fact"])
            if category_code:
                description_assessments.setdefault(category_code, set()).add(
                    observation["assessment"]
                )
    description_categories = {
        code
        for code, assessments in description_assessments.items()
        if assessments == {"present"}
    }
    current = decision is None and suggestion_is_current(
        session, report, analysis, policy, lock_mapping=False
    )
    category_advice = None
    if (
        report.pilot_workflow
        and current
        and report.category in FACT_CATEGORIES.values()
        and len(description_categories) == 1
        and report.category not in description_categories
    ):
        category = find_category(
            session, report.municipality_id, description_categories.pop()
        )
        if category and category.active:
            category_advice = category
    pilot_critical = (
        report.pilot_workflow and policy is not None and policy.priority == "critical"
    )
    context.update(
        policy=analysis.policy_snapshot or policy,
        decision=decision,
        candidates=candidates,
        current=current,
        observation_groups=observation_groups,
        category_advice=category_advice,
        can_review=not pilot_critical or staff_can(staff, "confirm_critical"),
        critical_escalation=current
        and pilot_critical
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
