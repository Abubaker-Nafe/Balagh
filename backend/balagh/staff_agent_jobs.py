# Queue, execute and display scoped Policy Assistant and Analytics runs using the same durable Worker.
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
from balagh.groq import GroqClient
from balagh.jenin_answers import ANSWER_MODEL
from balagh.jenin_embeddings import E5_VERSION, JeninEmbeddings
from balagh.jenin_retrieval import query_vector
from balagh.jobs import Claim, JobError
from balagh.knowledge_ingestion import MODEL_VERSION
from balagh.knowledge_retrieval import MAX_QUESTION_LENGTH, VectorLookup
from balagh.management import ReportFilters
from balagh.models import StaffUser, TelegramJob
from balagh.municipal_ai import municipal_ai_features
from balagh.permissions import staff_can
from balagh.staff_policy import (
    MAX_POLICY_EXCERPT,
    PolicyAnswerStatus,
    policy_passages,
    search_staff_sources_with_outcome,
    select_staff_policy_passages,
    staff_policy_excerpt,
    staff_policy_guidance,
)
from balagh.triage.embeddings import EmbeddingProvider, EmbeddingUnavailable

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


class PolicyPassage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: int = Field(gt=0)
    excerpt: str = Field(min_length=16, max_length=MAX_POLICY_EXCERPT)


class PolicySearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")

    sources: list[int] = Field(max_length=8)
    cited_source: int | None = Field(default=None, gt=0)
    excerpt: str | None = Field(default=None, min_length=16, max_length=MAX_POLICY_EXCERPT)
    passages: list[PolicyPassage] = Field(default_factory=list, max_length=3)
    answer_status: PolicyAnswerStatus | None = None
    answer_model: str | None = None
    selection_unavailable: bool = False
    vector_lookup: VectorLookup = "disabled"
    embedding_model: str | None = None
    upload_vector_lookup: VectorLookup | None = None
    upload_embedding_model: str | None = None

    @model_validator(mode="after")
    def validate_citation(self):
        if any(chunk_id <= 0 for chunk_id in self.sources) or len(set(self.sources)) != len(self.sources):
            raise ValueError("Every source must identify a distinct indexed passage.")
        if (self.cited_source is None) != (self.excerpt is None):
            raise ValueError("An excerpt requires a citation.")
        if self.cited_source is not None and self.cited_source not in self.sources:
            raise ValueError("The citation must reference a retrieved passage.")
        selected = {(item.chunk_id, item.excerpt) for item in self.passages}
        if len(selected) != len(self.passages) or any(item.chunk_id not in self.sources for item in self.passages):
            raise ValueError("Every selected excerpt must cite a distinct retrieved passage.")
        if self.passages and (self.cited_source, self.excerpt) != (self.passages[0].chunk_id, self.passages[0].excerpt):
            raise ValueError("The first passage must match the primary citation.")
        if self.answer_status is not None and (self.answer_status != "abstained") != bool(self.cited_source):
            raise ValueError("The answer status must match the cited evidence.")
        return self


StaffAgentResult = AnalyticsOutcome | PolicySearchResult


# Persist the question and the staff member's current authorization scope for the background job.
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


# Return a saved run only if the current caller still has permission under its captured scope.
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


# Retrieve eligible passages, extract Internal answers locally and use Groq only for eligible Public evidence.
def run_policy_search(
    session: Session, staff: StaffUser, question: str, jenin_municipality: str | None,
    jenin_embeddings: JeninEmbeddings | None, groq: GroqClient | None = None,
    upload_embeddings: EmbeddingProvider | None = None,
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
    retrieval = search_staff_sources_with_outcome(
        session, question, staff, jenin_municipality, vector=vector, upload_embeddings=upload_embeddings,
    )
    sources = retrieval.sources
    if embedding_model is None and upload_embeddings is not None:
        embedding_model, lookup = MODEL_VERSION, retrieval.vector_lookup
    local_answer = staff_policy_excerpt(question, sources)
    local_guidance = staff_policy_guidance(question, sources)
    selected = [local_answer or local_guidance] if (local_answer or local_guidance) else []
    status: PolicyAnswerStatus = "answered" if local_answer else "partial" if local_guidance else "abstained"
    answer_model = None
    selection_unavailable = False
    # Keep questions with a supported Internal match local. Only Public
    # passages can enter the Groq answer-selection context.
    local_internal = bool(selected and selected[0][1].scope == "internal")
    if groq is not None and sources and not local_internal:
        eligible = [source for source in sources if source.scope == "public" and policy_passages(source)]
        if eligible:
            answer_model = ANSWER_MODEL
            try:
                status, selected = select_staff_policy_passages(
                    question, eligible, groq, staff.municipality_id,
                )
            except JobError:
                # A validated local excerpt is still useful during a provider
                # outage or quota failure. Otherwise retain the normal retries.
                if not selected:
                    raise
                selection_unavailable = True
                status = "partial"
    answer = selected[0] if selected else None
    return PolicySearchResult(
        sources=[source.chunk_id for source in sources],
        cited_source=answer[1].chunk_id if answer else None,
        excerpt=answer[0] if answer else None,
        passages=[PolicyPassage(chunk_id=source.chunk_id, excerpt=excerpt) for excerpt, source in selected],
        answer_status=status,
        answer_model=answer_model,
        selection_unavailable=selection_unavailable,
        vector_lookup=lookup,
        embedding_model=embedding_model,
        upload_vector_lookup=retrieval.vector_lookup if upload_embeddings is not None else None,
        upload_embedding_model=MODEL_VERSION if upload_embeddings is not None else None,
    )


# Recheck the captured scope and dispatch the permitted policy or analytics workload.
def run_staff_agent(
    sessions: sessionmaker[Session], claim: Claim, reader: AnalyticsReader | None,
    *, municipal_ai_settings_enabled: bool, jenin_municipality: str | None,
    jenin_embeddings: JeninEmbeddings | None,
    policy_groq: GroqClient | None = None, policy_embeddings: EmbeddingProvider | None = None,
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
                    run_policy_search(session, staff, request.question, jenin_municipality, jenin_embeddings,
                                      policy_groq, policy_embeddings)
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


# Persist a validated run result and clear raw terminal input from the job.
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
                if result.embedding_model == E5_VERSION:
                    model_name = "E5/MiniLM" if result.upload_embedding_model else "E5"
                else:
                    model_name = "MiniLM"
                payload["provider"] = f"PostgreSQL and local {model_name}"
                payload["model"] = result.embedding_model
            if isinstance(result, PolicySearchResult) and result.answer_model:
                payload["provider"] += " and Groq"
                payload["model"] = result.answer_model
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
