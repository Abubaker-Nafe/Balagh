from dataclasses import asdict
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from balagh.db import department_for_category
from balagh.models import (
    DuplicateCandidate,
    DuplicateDecision,
    PolicyRule,
    Report,
    ReportEvent,
    ReportPhoto,
    TelegramJob,
    TriageAnalysis,
)
from balagh.triage.duplicates import MATCH_WINDOW
from balagh.triage.workflow import TriageInput, TriageResult


def latest_triage_job(session: Session, report_id: int) -> TelegramJob | None:
    return session.scalar(
        select(TelegramJob)
        .where(TelegramJob.report_id == report_id, TelegramJob.kind == "triage")
        .order_by(TelegramJob.id.desc())
        .limit(1)
    )


def unresolved_at(submitted_at: datetime):
    return and_(
        or_(Report.repaired_at.is_(None), Report.repaired_at > submitted_at),
        or_(Report.closed_at.is_(None), Report.closed_at > submitted_at),
    )


def prepare_triage(session: Session, report_id: int) -> TriageInput:
    report = session.get_one(Report, report_id)
    photo_observation = session.scalar(
        select(ReportPhoto.observation).where(ReportPhoto.report_id == report.id)
    )
    rules = session.scalars(
        select(PolicyRule)
        .where(
            PolicyRule.active.is_(True),
            or_(PolicyRule.category == report.category, PolicyRule.category.is_(None)),
        )
        .order_by(PolicyRule.id)
    ).all()
    decided_matches = (
        select(DuplicateDecision.first_report_id)
        .where(DuplicateDecision.second_report_id == report.id)
        .union_all(
            select(DuplicateDecision.second_report_id).where(
                DuplicateDecision.first_report_id == report.id
            )
        )
    )
    nearby = session.scalars(
        select(Report).where(
            Report.municipality_id == report.municipality_id,
            Report.category == report.category,
            Report.created_at >= report.created_at - MATCH_WINDOW,
            or_(
                Report.created_at < report.created_at,
                and_(Report.created_at == report.created_at, Report.id < report.id),
            ),
            unresolved_at(report.created_at),
            Report.id.not_in(decided_matches),
        )
    ).all()
    return TriageInput(
        report,
        photo_observation,
        department_for_category(session, report.municipality_id, report.category),
        list(rules),
        list(nearby),
    )


def save_triage(session: Session, job: TelegramJob, result: TriageResult) -> None:
    analysis = TriageAnalysis(
        job_id=job.id,
        report_version=result.report_version,
        department_id=result.department_id,
        policy_rule_id=result.policy_rule_id,
        review_reason=result.review_reason,
        observations=[asdict(observation) for observation in result.observations],
    )
    session.add(analysis)
    session.flush()
    session.add_all(
        DuplicateCandidate(analysis_id=job.id, **asdict(candidate))
        for candidate in result.candidates
    )
    if analysis.review_reason or analysis.policy_rule_id is None:
        return

    report = session.get_one(Report, job.report_id, with_for_update=True)
    if report.version != analysis.report_version:
        return
    if report.status == "closed":
        analysis.review_reason = "The report was closed before automatic approval."
        return
    if report.priority is not None or report.department_id not in (
        None,
        analysis.department_id,
    ):
        analysis.review_reason = (
            "This report has an existing priority or routing correction."
        )
        return

    policy = session.get_one(
        PolicyRule, analysis.policy_rule_id, with_for_update={"read": True}
    )
    supported = {
        observation.fact
        for observation in result.observations
        if observation.assessment == "present"
    }
    mapped_department = department_for_category(
        session, report.municipality_id, report.category
    )
    if (
        not policy.active
        or policy.category not in (None, report.category)
        or not set(policy.conditions) <= supported
        or mapped_department is None
        or mapped_department != analysis.department_id
    ):
        analysis.review_reason = (
            "Confirm the current policy and department before applying this suggestion."
        )
        return

    session.add(
        ReportEvent(
            report_id=report.id,
            analysis_id=analysis.job_id,
            action="triage_auto_approved",
            previous_department_id=report.department_id,
            new_department_id=mapped_department,
            previous_priority=report.priority,
            new_priority=policy.priority,
        )
    )
    report.department_id = mapped_department
    report.priority = policy.priority
    report.version += 1
