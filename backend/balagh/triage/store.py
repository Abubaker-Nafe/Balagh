from dataclasses import asdict
from datetime import datetime, timedelta

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.orm import Session

from balagh.db import department_for_category
from balagh.models import (
    DuplicateCandidate,
    DuplicateDecision,
    PolicyRule,
    Report,
    ReportCategory,
    ReportPhoto,
    ReportRelationship,
    TelegramJob,
    TriageAnalysis,
)
from balagh.triage.duplicates import MATCH_WINDOW, MAX_DISTANCE_METERS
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


def duplicate_eligibility(report: Report):
    if not report.pilot_workflow:
        return unresolved_at(report.created_at)
    return and_(
        or_(Report.repaired_at.is_(None), Report.repaired_at > report.created_at),
        or_(
            Report.closed_at.is_(None),
            Report.closed_at > report.created_at,
            Report.closure_type.in_(("administrative", "no_response")),
        ),
        Report.status != "rejected",
        Report.id.not_in(select(ReportRelationship.secondary_report_id)),
    )


def spatial_candidates(report: Report, radius: int):
    if report.latitude is None or report.longitude is None:
        return (
            Report.location_kind == "written"
            if report.location_kind == "written"
            else false()
        )
    lat_delta = func.radians(Report.latitude - report.latitude)
    lon_delta = func.radians(Report.longitude - report.longitude)
    haversine = func.power(func.sin(lat_delta / 2), 2) + func.cos(
        func.radians(Report.latitude)
    ) * func.cos(func.radians(report.latitude)) * func.power(func.sin(lon_delta / 2), 2)
    distance = 12_742_000 * func.asin(
        func.sqrt(func.least(1.0, func.greatest(0.0, haversine)))
    )
    return and_(
        Report.latitude.is_not(None), Report.longitude.is_not(None), distance <= radius
    )


def prepare_triage(
    session: Session,
    report_id: int,
    *,
    pilot_lookback_days: int = 90,
    pilot_radius_meters: int = MAX_DISTANCE_METERS,
) -> TriageInput:
    report = session.get_one(Report, report_id)
    department_id = department_for_category(
        session, report.municipality_id, report.category
    )
    categories = {report.category}
    window, radius = MATCH_WINDOW, MAX_DISTANCE_METERS
    if report.pilot_workflow:
        window, radius = timedelta(days=pilot_lookback_days), pilot_radius_meters
        if department_id is not None:
            categories.update(
                session.scalars(
                    select(ReportCategory.code).where(
                        ReportCategory.municipality_id == report.municipality_id,
                        ReportCategory.department_id == department_id,
                    )
                )
            )
    photo_query = (
        select(ReportPhoto.position, ReportPhoto.observation)
        .where(ReportPhoto.report_id == report.id, ReportPhoto.observation.is_not(None))
        .order_by(ReportPhoto.position)
    )
    if not report.pilot_workflow:
        photo_query = photo_query.where(ReportPhoto.position == 1)
    photo_observations = tuple(
        (position, observation)
        for position, observation in session.execute(photo_query)
        if observation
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
    if report.pilot_workflow:
        location_filter = spatial_candidates(report, radius)
    else:
        location_filter = and_(
            Report.latitude.is_not(None), Report.longitude.is_not(None)
        )
    nearby = session.scalars(
        select(Report).where(
            Report.municipality_id == report.municipality_id,
            Report.category.in_(categories),
            location_filter,
            Report.created_at >= report.created_at - window,
            or_(
                Report.created_at < report.created_at,
                and_(Report.created_at == report.created_at, Report.id < report.id),
            ),
            duplicate_eligibility(report),
            Report.id.not_in(decided_matches),
        )
    ).all()
    return TriageInput(
        report,
        photo_observations,
        department_id,
        list(rules),
        list(nearby),
        window,
        radius,
        frozenset(categories),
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
    session: Session,
    report: Report,
    analysis: TriageAnalysis,
    policy: PolicyRule | None,
    *,
    lock_mapping: bool = True,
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
        session, report.municipality_id, report.category, lock=lock_mapping
    )
