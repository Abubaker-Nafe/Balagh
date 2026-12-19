from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from balagh.analytics_agent import (
    AnalyticsOutcome,
    audit_analytics,
    denied_analytics,
    evaluate_analytics,
)
from balagh.analytics_db import AnalyticsReader, AnalyticsUnavailable
from balagh.jenin_embeddings import E5_VERSION, JeninEmbeddings
from balagh.jenin_retrieval import query_vector
from balagh.jobs import Claim, JobError
from balagh.knowledge_retrieval import MAX_QUESTION_LENGTH, VectorLookup
from balagh.management import ReportFilters
from balagh.models import StaffUser, TelegramJob
from balagh.municipal_ai import municipal_ai_features
from balagh.permissions import staff_can
from balagh.staff_policy import search_staff_sources, staff_policy_excerpt
from balagh.triage.embeddings import EmbeddingUnavailable

StaffAgentKind = Literal["staff_policy", "staff_analytics"]
STAFF_AGENT_KINDS = ("staff_policy", "staff_analytics")
ACCESS_ACTION = {"staff_policy": "search_knowledge", "staff_analytics": "view_workload"}


class StaffAgentScope(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")

    staff_id: int
    municipality_id: str
    role: str
    department_id: int | None

    @classmethod
    def for_staff(cls, staff: StaffUser):
        return cls(staff_id=staff.id, municipality_id=staff.municipality_id,
                   role=staff.role, department_id=staff.department_id)

    def permits(self, staff: StaffUser | None, kind: str) -> bool:
        return bool(staff and staff.active and self == self.for_staff(staff)
                    and staff_can(staff, ACCESS_ACTION[kind]))


class StaffAgentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    requested_at: datetime
    filters: ReportFilters | None = None


class PolicySearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")

    sources: list[int] = Field(max_length=8)
    cited_source: int | None = Field(default=None, gt=0)
    excerpt: str | None = Field(default=None, min_length=16, max_length=700)
    vector_lookup: VectorLookup = "disabled"
    embedding_model: str | None = None

    @model_validator(mode="after")
    def validate_citation(self):
        if any(chunk_id <= 0 for chunk_id in self.sources) or len(set(self.sources)) != len(self.sources):
            raise ValueError("Every source must identify a distinct indexed passage.")
        if (self.cited_source is None) != (self.excerpt is None):
            raise ValueError("An excerpt requires a citation.")
        if self.cited_source is not None and self.cited_source not in self.sources:
            raise ValueError("The citation must reference a retrieved passage.")
        return self


StaffAgentResult = AnalyticsOutcome | PolicySearchResult


def queue_staff_agent(
    session: Session, staff: StaffUser, kind: StaffAgentKind, question: str,
    *, filters: ReportFilters | None = None,
) -> TelegramJob:
    request = StaffAgentInput(question=question.replace("\x00", " "), requested_at=datetime.now(UTC), filters=filters)
    job = TelegramJob(
        kind=kind, event_key=f"staff-agent:{uuid4().hex}", payload={
            "scope": StaffAgentScope.for_staff(staff).model_dump(mode="json"),
            "input": request.model_dump(mode="json"),
            "provider": "PostgreSQL",
            "model": None,
        },
    )
    session.add(job)
    session.flush()
    return job


def staff_agent_run(session: Session, staff: StaffUser, kind: StaffAgentKind, job_id: int) -> TelegramJob:
    job = session.get(TelegramJob, job_id)
    if job is None or job.kind != kind:
        raise HTTPException(status_code=404, detail="Run not found.")
    try:
        scope = StaffAgentScope.model_validate(job.payload.get("scope"))
    except ValidationError:
        raise HTTPException(status_code=404, detail="Run not found.") from None
    if not scope.permits(staff, kind):
        raise HTTPException(status_code=404, detail="Run not found.")
    return job


def run_policy_search(
    session: Session, staff: StaffUser, question: str, jenin_municipality: str | None,
    jenin_embeddings: JeninEmbeddings | None,
) -> PolicySearchResult:
    vector = None
    embedding_model = None
    lookup: VectorLookup = "disabled"
    if jenin_embeddings is not None and staff.municipality_id == jenin_municipality:
        embedding_model = E5_VERSION
        try:
            vector = query_vector(jenin_embeddings, question)
        except EmbeddingUnavailable:
            lookup = "unavailable"
        else:
            lookup = "used"
    sources = search_staff_sources(session, question, staff, jenin_municipality, vector=vector)
    answer = staff_policy_excerpt(question, sources)
    return PolicySearchResult(
        sources=[source.chunk_id for source in sources],
        cited_source=answer[1].chunk_id if answer else None,
        excerpt=answer[0] if answer else None,
        vector_lookup=lookup,
        embedding_model=embedding_model,
    )


def run_staff_agent(
    sessions: sessionmaker[Session], claim: Claim, reader: AnalyticsReader | None,
    *, municipal_ai_settings_enabled: bool, jenin_municipality: str | None,
    jenin_embeddings: JeninEmbeddings | None,
) -> StaffAgentResult:
    try:
        scope = StaffAgentScope.model_validate(claim.payload.get("scope"))
        request = StaffAgentInput.model_validate(claim.payload.get("input"))
    except ValidationError:
        raise JobError("The saved staff request is invalid.", retryable=False) from None
    try:
        with sessions() as session:
            session.execute(text("SET TRANSACTION READ ONLY"))
            session.execute(text("SET LOCAL statement_timeout = '5s'"))
            staff = session.get(StaffUser, scope.staff_id)
            if not scope.permits(staff, claim.kind):
                raise JobError("Staff access changed.", retryable=False)
            if claim.kind == "staff_policy":
                features = municipal_ai_features(session, scope.municipality_id, municipal_ai_settings_enabled)
                if not features.staff_policy_search:
                    raise JobError("Policy search is paused by the municipality.", retryable=False)
                return PolicySearchResult.model_validate(
                    run_policy_search(session, staff, request.question, jenin_municipality, jenin_embeddings)
                )
            try:
                return AnalyticsOutcome.model_validate(evaluate_analytics(
                    reader, staff, request.question, request.filters or ReportFilters(), request.requested_at,
                ))
            except HTTPException as error:
                return denied_analytics(error)
            except AnalyticsUnavailable as error:
                raise JobError(str(error), retryable=False) from None
    except ValidationError:
        raise JobError("The staff agent returned invalid structured output.") from None
    except DBAPIError:
        raise JobError("The staff agent query could not complete.") from None


def finish_staff_agent(session: Session, job: TelegramJob, result: StaffAgentResult | None) -> None:
    payload = dict(job.payload)
    try:
        scope = StaffAgentScope.model_validate(payload.get("scope"))
        request = StaffAgentInput.model_validate(payload.get("input"))
    except ValidationError:
        scope = request = None
    if result is not None:
        staff = session.get(StaffUser, scope.staff_id, with_for_update={"read": True}) if scope else None
        if scope is None or not scope.permits(staff, job.kind):
            job.state, job.sent_at, job.last_error = "failed", None, "Staff access changed."
            result = None
        else:
            payload["result"] = result.model_dump(mode="json")
            if isinstance(result, PolicySearchResult) and result.embedding_model:
                payload["provider"] = "PostgreSQL and local E5"
                payload["model"] = result.embedding_model
    if job.kind == "staff_analytics" and scope and request:
        audit_analytics(
            session, scope.municipality_id, scope.staff_id, request.question,
            result if isinstance(result, AnalyticsOutcome) else AnalyticsOutcome(
                status="unavailable", message=job.last_error or "The analytics run failed.",
            ), job_id=job.id,
        )
    # The original question and filters are needed only while execution can resume.
    payload.pop("input", None)
    job.payload = payload
