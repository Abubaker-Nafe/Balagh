from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from balagh.models import (
    DuplicateCandidate,
    DuplicateDecision,
    PolicyRule,
    Report,
    ReportEvent,
    StaffUser,
    TriageAnalysis,
)
from balagh.permissions import report_scope, staff_can
from balagh.triage.store import latest_triage_job, suggestion_is_current, unresolved_at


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
    context = {"job": job, "analysis": analysis, "duplicates": decisions}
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
            unresolved_at(report.created_at),
        )
        .order_by(DuplicateCandidate.score.desc(), Report.id.desc())
    ).all()
    context.update(
        policy=analysis.policy_snapshot or policy,
        decision=decision,
        candidates=candidates,
        current=decision is None and suggestion_is_current(session, report, analysis, policy),
        can_apply=(
            (analysis.department_id is not None or analysis.policy_rule_id is not None)
            and (staff_can(staff, "route") or analysis.department_id in (None, report.department_id))
        ),
    )
    return context
