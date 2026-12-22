# Read saved independent suggestion decisions and track the report version reviewed by staff.
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from balagh.models import MunicipalAudit, Report, StaffUser, TriageAnalysis

SuggestionKind = Literal["department", "priority", "category"]
SUGGESTION_KINDS = ("department", "priority", "category")
APPLIED = "suggestion_applied"
DISMISSED = "suggestion_dismissed"


@dataclass(frozen=True)
class SuggestionDecision:
    action: str
    actor: str
    report_version: int
    created_at: datetime


def suggestion_decisions(
    session: Session, report_ids: list[int],
) -> dict[tuple[int, int], dict[str, SuggestionDecision]]:
    if not report_ids:
        return {}
    rows = session.execute(
        select(MunicipalAudit, StaffUser.username)
        .join(Report, and_(
            Report.id == MunicipalAudit.subject_id,
            Report.municipality_id == MunicipalAudit.municipality_id,
        ))
        .join(StaffUser, StaffUser.id == MunicipalAudit.actor_id)
        .where(MunicipalAudit.subject_id.in_(report_ids), MunicipalAudit.action.in_((APPLIED, DISMISSED)))
        .order_by(MunicipalAudit.id)
    )
    results = {}
    for audit, actor in rows:
        analysis_id = audit.after.get("analysis_id")
        kind = audit.after.get("suggestion")
        version = audit.after.get("report_version")
        if kind in SUGGESTION_KINDS and isinstance(analysis_id, int) and isinstance(version, int):
            results.setdefault((audit.subject_id, analysis_id), {})[kind] = SuggestionDecision(
                action=audit.action, actor=actor, report_version=version, created_at=audit.created_at,
            )
    return results


def reviewed_report_version(analysis: TriageAnalysis, decisions: dict[str, SuggestionDecision]) -> int:
    # Department and priority decisions change official fields while the
    # evidence snapshot stays valid. A category correction needs new analysis.
    versions = [result.report_version for kind, result in decisions.items() if kind != "category"]
    return max(analysis.report_version, *versions) if versions else analysis.report_version
