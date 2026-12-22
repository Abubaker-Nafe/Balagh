# LangGraph Report Triage Agent coordinates evidence extraction, deterministic policy rules and independent duplicate ranking.
import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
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
    DUPLICATE_RANKER_VERSION,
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
    report_excerpts,
    school_blockage_observations,
    verify_observations,
)
from balagh.triage.provenance import (
    DuplicateEvidence,
    ModelSource,
    SuggestionProvenance,
    find_category_hint,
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
    evidence_and_priority: bool = True
    semantic_duplicates: bool = True
    category_id: int | None = None
    active_categories: frozenset[str] = frozenset()
    photo_models: dict[int, ModelSource] = field(default_factory=dict)


@dataclass(frozen=True)
class TriageResult:
    report_version: int
    department_id: int | None
    policy_rule_id: int | None
    review_reason: str | None
    observations: list[Observation]
    candidates: list[Candidate]
    policy_snapshot: dict | None = None
    provenance: SuggestionProvenance | None = None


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
    priority_observations: list[int]
    candidates: list[Candidate]


class PolicyRecommendation(TypedDict):
    policy_rule_id: int | None
    review_reason: str | None
    priority_observations: list[int]


OBSERVATIONS = TypeAdapter(list[Observation])
CANDIDATES = TypeAdapter(list[Candidate])
POLICY_RECOMMENDATION = TypeAdapter(PolicyRecommendation)
PRIORITY_EVALUATOR_VERSION = 2


# Invoke a stage directly or through its persisted checkpoint using the input fingerprint.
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


# Capture rule content and version as evidence for the resulting recommendation.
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


# Choose the strongest satisfied policy only after checking conflicting or uncertain observations and same-incident photo grounding.
def select_policy(state: TriageState) -> PolicyRecommendation:
    observations = state["observations"]
    assessments: dict[str, set[str]] = defaultdict(set)
    for observation in observations:
        assessments[observation.fact].add(observation.assessment)
    if any({"present", "absent"} <= values for values in assessments.values()):
        return {
            "policy_rule_id": None,
            "review_reason": "The report evidence conflicts. Review the original sources.",
            "priority_observations": [],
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
    critical_without_school_access = (
        rule is not None
        and rule.priority == "critical"
        and "school_access_blocked" not in rule.conditions
    )
    if (
        not critical_without_school_access
        and mentions_school(state["excerpts"])
        and not (assessments["school_access_blocked"] & {"present", "absent"})
    ):
        return {
            "policy_rule_id": None,
            "review_reason": "The report mentions a school. Verify whether the issue blocks access.",
            "priority_observations": [],
        }
    if any(
        values == {"uncertain"} and (fact != "school_access_blocked" or not critical_without_school_access)
        for fact, values in assessments.items()
    ):
        return {
            "policy_rule_id": None,
            "review_reason": "The evidence leaves a policy condition uncertain.",
            "priority_observations": [],
        }
    if rule is None:
        return {
            "policy_rule_id": None,
            "review_reason": "The available evidence does not establish a priority rule.",
            "priority_observations": [],
        }
    supporting = [
        index for index, item in enumerate(observations)
        if item.assessment == "present" and item.fact in rule.conditions
    ]
    if rule.priority in ("high", "critical"):
        confirmed = [index for index in supporting if observations[index].source == "description"]
        confirmed_facts = {
            observations[index].fact for index in confirmed
        }
        photo_conditions = set(rule.conditions) - confirmed_facts
        photo_evidence = []
        if photo_conditions == {"school_access_blocked"}:
            photo_evidence = school_blockage_observations(
                state["report_input"].report.description,
                observations,
                confirmed_facts,
            )
        if photo_conditions and not photo_evidence:
            return {
                "policy_rule_id": None,
                "review_reason": (
                    "The photo does not establish that the blocked access and "
                    "the reported issue are part of the same incident."
                ),
                "priority_observations": [],
            }
        supporting = confirmed + photo_evidence
    return {
        "policy_rule_id": rule.id,
        "review_reason": None,
        "priority_observations": sorted(supporting),
    }


class TriageWorkflow:
    # Construct parallel evidence and duplicate branches; policy evaluation depends on the evidence branch.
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

    # Build source-labeled inputs, ask the evidence provider and validate the typed findings.
    def _extract_observations(self, state: TriageState) -> dict:
        report_input = state["report_input"]
        if not report_input.evidence_and_priority:
            return {"observations": [], "evidence_available": False, "evidence_retry": None}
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

    # Evaluate supported facts against the snapshot of municipal rules, recording a review reason when evidence is insufficient.
    def _apply_policy(self, state: TriageState) -> dict:
        if not state["report_input"].evidence_and_priority:
            return {
                "policy_rule_id": None,
                "review_reason": "AI evidence and priority suggestions are paused. Review the source material manually.",
            }
        if not state["evidence_available"]:
            return {
                "policy_rule_id": None,
                "review_reason": "Evidence extraction unavailable. Review the source material manually.",
            }
        outcome = execute_stage(
            state,
            "priority",
            fingerprint(
                PRIORITY_EVALUATOR_VERSION,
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

    # Gather eligible older reports and combine lexical, location and optional local semantic evidence.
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
        if report_input.semantic_duplicates and self._embeddings is not None and eligible:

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

    # Invoke the graph and assemble a typed recommendation with model, evidence and policy provenance for staff review.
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
        report = report_input.report
        observations = result["observations"]
        candidates = result["candidates"]
        category_hint = find_category_hint(observations, report.category) if report.pilot_workflow else None
        if category_hint and category_hint.code not in report_input.active_categories:
            category_hint = None
        versions = {item.id: item.version for item in report_input.older_reports}
        provenance = SuggestionProvenance(
            submitted_category=report.category,
            category_id=report_input.category_id,
            category_hint=category_hint,
            priority_observations=result.get("priority_observations", []),
            priority_evaluator_version=PRIORITY_EVALUATOR_VERSION,
            extraction=ModelSource(
                provider="Groq" if self._evidence_model else "Evidence provider",
                model=self._evidence_model,
            ) if result["evidence_available"] else None,
            photo_models=report_input.photo_models,
            duplicate_ranker_version=DUPLICATE_RANKER_VERSION,
            duplicates={
                item.matched_report_id: DuplicateEvidence(
                    report_version=versions[item.matched_report_id],
                    embedding=ModelSource(provider="Multilingual embeddings", model=self._embedding_model)
                    if item.semantic_similarity is not None else None,
                )
                for item in candidates
            },
        )
        return TriageResult(
            report.version,
            report_input.department_id,
            policy_id,
            result["review_reason"],
            observations,
            candidates,
            policy_snapshot(rule) if rule is not None else None,
            provenance,
        )
