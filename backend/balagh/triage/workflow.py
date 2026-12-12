import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import timedelta

from langgraph.graph import END, START, StateGraph
from pydantic import TypeAdapter
from typing_extensions import TypedDict

from balagh.jobs import JobError
from balagh.models import PRIORITIES, PolicyRule, Report
from balagh.triage.checkpoints import (
    Stage,
    StageOutcome,
    TriageCheckpoints,
    fingerprint,
)
from balagh.triage.duplicates import (
    MATCH_WINDOW,
    MAX_DISTANCE_METERS,
    Candidate,
    eligible_matches,
    rank_matches,
)
from balagh.triage.embeddings import EmbeddingProvider, EmbeddingUnavailable
from balagh.triage.evidence import (
    EvidenceProvider,
    Excerpt,
    Observation,
    mentions_school,
    photo_supports_school_blockage,
    report_excerpts,
    verify_observations,
)
from balagh.triage.report_embeddings import ReportEmbeddingCache

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TriageInput:
    report: Report
    photo_observations: tuple[tuple[int, str], ...]
    department_id: int | None
    rules: list[PolicyRule]
    older_reports: list[Report]
    match_window: timedelta = MATCH_WINDOW
    match_radius: int = MAX_DISTANCE_METERS
    compatible_categories: frozenset[str] | None = None


@dataclass(frozen=True)
class TriageResult:
    report_version: int
    department_id: int | None
    policy_rule_id: int | None
    review_reason: str | None
    observations: list[Observation]
    candidates: list[Candidate]
    policy_snapshot: dict | None = None


class TriageState(TypedDict, total=False):
    report_input: TriageInput
    checkpoints: TriageCheckpoints
    excerpts: list[Excerpt]
    observations: list[Observation]
    evidence_available: bool
    evidence_retry: JobError | None
    priority_retry: JobError | None
    duplicate_retry: JobError | None
    policy_rule_id: int | None
    review_reason: str | None
    candidates: list[Candidate]


class PolicyRecommendation(TypedDict):
    policy_rule_id: int | None
    review_reason: str | None


OBSERVATIONS = TypeAdapter(list[Observation])
CANDIDATES = TypeAdapter(list[Candidate])
POLICY_RECOMMENDATION = TypeAdapter(PolicyRecommendation)


def execute_stage[T](
    state: TriageState,
    stage: Stage,
    input_key: str,
    schema: TypeAdapter[T],
    compute: Callable[[], T],
    *,
    provider: str,
    model: str | None = None,
) -> StageOutcome[T]:
    checkpoints = state.get("checkpoints")
    if checkpoints is None:
        return StageOutcome(compute())
    return checkpoints.execute(
        stage, input_key, schema, compute, provider=provider, model=model
    )


def policy_snapshot(rule: PolicyRule) -> dict:
    return {
        "code": rule.code,
        "category": rule.category,
        "document": rule.document,
        "version": rule.version,
        "section": rule.section,
        "title": rule.title,
        "priority": rule.priority,
        "conditions": list(rule.conditions),
    }


def select_policy(state: TriageState) -> PolicyRecommendation:
    assessments: dict[str, set[str]] = defaultdict(set)
    for observation in state["observations"]:
        assessments[observation.fact].add(observation.assessment)
    if any({"present", "absent"} <= values for values in assessments.values()):
        return {
            "policy_rule_id": None,
            "review_reason": "The report evidence conflicts. Review the original sources.",
        }
    if mentions_school(state["excerpts"]) and not (
        assessments["school_access_blocked"] & {"present", "absent"}
    ):
        return {
            "policy_rule_id": None,
            "review_reason": "The report mentions a school. Verify whether the issue blocks access.",
        }
    if any(values == {"uncertain"} for values in assessments.values()):
        return {
            "policy_rule_id": None,
            "review_reason": "The evidence leaves a policy condition uncertain.",
        }

    supported = {fact for fact, values in assessments.items() if "present" in values}
    rule = max(
        (
            rule
            for rule in state["report_input"].rules
            if set(rule.conditions) <= supported
        ),
        key=lambda rule: PRIORITIES.index(rule.priority),
        default=None,
    )
    if rule is None:
        return {
            "policy_rule_id": None,
            "review_reason": "The available evidence does not establish a priority rule.",
        }
    if rule.priority in ("high", "critical"):
        confirmed_facts = {
            item.fact
            for item in state["observations"]
            if item.source == "description" and item.assessment == "present"
        }
        photo_conditions = set(rule.conditions) - confirmed_facts
        if photo_conditions and (
            photo_conditions != {"school_access_blocked"}
            or not photo_supports_school_blockage(
                state["report_input"].report.description,
                state["observations"],
                confirmed_facts.intersection(rule.conditions),
            )
        ):
            return {
                "policy_rule_id": None,
                "review_reason": (
                    "The photo does not establish that the blocked access and "
                    "the reported issue are part of the same incident."
                ),
            }
    return {"policy_rule_id": rule.id, "review_reason": None}


class TriageWorkflow:
    def __init__(
        self,
        provider: EvidenceProvider,
        embeddings: EmbeddingProvider | None = None,
        *,
        evidence_model: str | None = None,
        embedding_model: str | None = None,
        report_embeddings: ReportEmbeddingCache | None = None,
    ) -> None:
        self._provider = provider
        self._embeddings = embeddings
        self._evidence_model = evidence_model
        self._embedding_model = embedding_model
        self._report_embeddings = report_embeddings
        graph = StateGraph(TriageState)
        graph.add_node("extract_observations", self._extract_observations)
        graph.add_node("apply_policy", self._apply_policy)
        graph.add_node("find_duplicates", self._find_duplicates)
        graph.add_edge(START, "extract_observations")
        graph.add_edge(START, "find_duplicates")
        graph.add_edge("extract_observations", "apply_policy")
        graph.add_edge(["apply_policy", "find_duplicates"], END)
        self._graph = graph.compile()

    def _extract_observations(self, state: TriageState) -> dict:
        report_input = state["report_input"]
        excerpts = report_excerpts(
            report_input.report.description, report_input.photo_observations
        )
        outcome = execute_stage(
            state,
            "evidence",
            fingerprint([asdict(item) for item in excerpts]),
            OBSERVATIONS,
            lambda: verify_observations(excerpts, self._provider.extract(excerpts)),
            provider="Groq" if self._evidence_model else "Evidence provider",
            model=self._evidence_model,
        )
        return {
            "excerpts": excerpts,
            "observations": outcome.value or [],
            "evidence_available": outcome.value is not None,
            "evidence_retry": outcome.retry,
        }

    def _apply_policy(self, state: TriageState) -> dict:
        if not state["evidence_available"]:
            return {
                "policy_rule_id": None,
                "review_reason": "Evidence extraction unavailable. Review the source material manually.",
            }
        outcome = execute_stage(
            state,
            "priority",
            fingerprint(
                [asdict(item) for item in state["excerpts"]],
                [asdict(item) for item in state["observations"]],
                [
                    (rule.id, policy_snapshot(rule))
                    for rule in state["report_input"].rules
                ],
            ),
            POLICY_RECOMMENDATION,
            lambda: select_policy(state),
            provider="Policy rules",
        )
        if outcome.value is None:
            return {
                "policy_rule_id": None,
                "review_reason": "Priority rules unavailable. Review this report manually.",
                "priority_retry": outcome.retry,
            }
        return outcome.value

    def _find_duplicates(self, state: TriageState) -> dict:
        report_input = state["report_input"]
        report = report_input.report
        window, radius = report_input.match_window, report_input.match_radius
        eligible = eligible_matches(
            report,
            report_input.older_reports,
            window=window,
            radius=radius,
            categories=report_input.compatible_categories,
        )
        input_key = fingerprint(
            report.description,
            report.location_kind,
            report.latitude,
            report.longitude,
            report.written_location,
            report_input.match_window.total_seconds(),
            report_input.match_radius,
            sorted(report_input.compatible_categories or ()),
            [
                (
                    item.report.id,
                    item.report.version,
                    item.age.total_seconds(),
                    item.distance,
                    item.lexical_similarity,
                    item.location_similarity,
                )
                for item in sorted(eligible, key=lambda item: item.report.id)
            ],
        )
        lexical = execute_stage(
            state,
            "lexical_duplicates",
            input_key,
            CANDIDATES,
            lambda: rank_matches(report, eligible, window=window, radius=radius),
            provider="Location and text",
        )
        candidates = lexical.value or []
        retry = lexical.retry
        if self._embeddings is not None and eligible:

            def semantic_candidates() -> list[Candidate]:
                try:
                    return rank_matches(
                        report, eligible, self._embeddings, window=window, radius=radius,
                        report_embeddings=self._report_embeddings,
                    )
                except EmbeddingUnavailable:
                    raise JobError(
                        "Duplicate embeddings unavailable",
                        retryable=report.pilot_workflow,
                    ) from None

            try:
                semantic = execute_stage(
                    state,
                    "semantic_duplicates",
                    input_key,
                    CANDIDATES,
                    semantic_candidates,
                    provider="Multilingual embeddings",
                    model=self._embedding_model,
                )
            except JobError:
                if "checkpoints" in state:
                    raise
                logger.warning(
                    "Duplicate embeddings unavailable. Using lexical matching."
                )
            else:
                if semantic.value is not None:
                    candidates = semantic.value
                retry = max(
                    (error for error in (retry, semantic.retry) if error is not None),
                    key=lambda error: error.retry_after,
                    default=None,
                )
        return {"candidates": candidates, "duplicate_retry": retry}

    def run(
        self, report_input: TriageInput, checkpoints: TriageCheckpoints | None = None
    ) -> TriageResult:
        state: TriageState = {"report_input": report_input}
        if checkpoints is not None:
            state["checkpoints"] = checkpoints
        result = self._graph.invoke(state)
        retries = [
            error
            for error in (
                result["evidence_retry"],
                result.get("priority_retry"),
                result["duplicate_retry"],
            )
            if error
        ]
        if retries:
            raise JobError(
                "AI stage retry scheduled",
                retry_after=max(error.retry_after for error in retries),
            )
        policy_id = result["policy_rule_id"]
        rule = next((rule for rule in report_input.rules if rule.id == policy_id), None)
        return TriageResult(
            report_input.report.version,
            report_input.department_id,
            policy_id,
            result["review_reason"],
            result["observations"],
            result["candidates"],
            policy_snapshot(rule) if rule is not None else None,
        )
