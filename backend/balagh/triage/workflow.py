import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from balagh.models import PRIORITIES, PolicyRule, Report
from balagh.triage.duplicates import Candidate, rank_candidates
from balagh.triage.embeddings import EmbeddingProvider, EmbeddingUnavailable
from balagh.triage.evidence import (
    EvidenceProvider,
    Excerpt,
    Observation,
    mentions_school,
    report_excerpts,
    verify_observations,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TriageInput:
    report: Report
    photo_observation: str | None
    department_id: int | None
    rules: list[PolicyRule]
    older_reports: list[Report]


@dataclass(frozen=True)
class TriageResult:
    report_version: int
    department_id: int | None
    policy_rule_id: int | None
    review_reason: str | None
    observations: list[Observation]
    candidates: list[Candidate]


class TriageState(TypedDict, total=False):
    report_input: TriageInput
    excerpts: list[Excerpt]
    observations: list[Observation]
    policy_rule_id: int | None
    review_reason: str | None
    candidates: list[Candidate]


def select_policy(state: TriageState) -> dict:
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
    return {"policy_rule_id": rule.id, "review_reason": None}


class TriageWorkflow:
    def __init__(
        self, provider: EvidenceProvider, embeddings: EmbeddingProvider | None = None
    ) -> None:
        self._provider = provider
        self._embeddings = embeddings
        graph = StateGraph(TriageState)
        graph.add_node("extract_observations", self._extract_observations)
        graph.add_node("apply_policy", select_policy)
        graph.add_node("find_duplicates", self._find_duplicates)
        graph.add_edge(START, "extract_observations")
        graph.add_edge("extract_observations", "apply_policy")
        graph.add_edge("apply_policy", "find_duplicates")
        graph.add_edge("find_duplicates", END)
        self._graph = graph.compile()

    def _extract_observations(self, state: TriageState) -> dict:
        report_input = state["report_input"]
        excerpts = report_excerpts(
            report_input.report.description, report_input.photo_observation
        )
        return {
            "excerpts": excerpts,
            "observations": verify_observations(
                excerpts, self._provider.extract(excerpts)
            ),
        }

    def _find_duplicates(self, state: TriageState) -> dict:
        report_input = state["report_input"]
        try:
            candidates = rank_candidates(
                report_input.report, report_input.older_reports, self._embeddings
            )
        except EmbeddingUnavailable:
            logger.warning("Duplicate embeddings unavailable. Using lexical matching.")
            candidates = rank_candidates(
                report_input.report, report_input.older_reports
            )
        return {"candidates": candidates}

    def run(self, report_input: TriageInput) -> TriageResult:
        result = self._graph.invoke({"report_input": report_input})
        return TriageResult(
            report_input.report.version,
            report_input.department_id,
            result["policy_rule_id"],
            result["review_reason"],
            result["observations"],
            result["candidates"],
        )
