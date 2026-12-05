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
from balagh.triage.store import latest_triage_job


def triage_context(session: Session, report: Report) -> dict:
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
            Report.municipality_id == report.municipality_id,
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
            Report.municipality_id == report.municipality_id,
            Report.id.not_in(decided_ids),
            or_(Report.repaired_at.is_(None), Report.repaired_at > report.created_at),
        )
        .order_by(DuplicateCandidate.score.desc(), Report.id.desc())
    ).all()
    context.update(
        policy=policy,
        decision=decision,
        candidates=candidates,
        current=analysis.report_version == report.version
        and (policy is None or policy.active),
    )
    return context
