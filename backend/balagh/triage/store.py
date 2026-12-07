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
    ReportPhoto,
    TelegramJob,
    TriageAnalysis,
)
from balagh.triage.duplicates import MATCH_WINDOW
from balagh.triage.workflow import TriageInput, TriageResult, policy_snapshot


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
        policy_snapshot=result.policy_snapshot,
        review_reason=result.review_reason,
        observations=[asdict(observation) for observation in result.observations],
    )
    session.add(analysis)
    session.flush()
    session.add_all(
        DuplicateCandidate(analysis_id=job.id, **asdict(candidate))
        for candidate in result.candidates
    )


def suggestion_is_current(
    session: Session, report: Report, analysis: TriageAnalysis, policy: PolicyRule | None
) -> bool:
    if report.status == "closed" or report.version != analysis.report_version:
        return False
    if analysis.policy_rule_id is not None and (
        policy is None
        or not policy.active
        or policy.category not in (None, report.category)
        or analysis.policy_snapshot != policy_snapshot(policy)
    ):
        return False
    return analysis.department_id == department_for_category(
        session, report.municipality_id, report.category
    )
