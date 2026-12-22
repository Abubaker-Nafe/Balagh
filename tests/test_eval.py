# Verify that the fixed synthetic evaluation split, policy snapshot and scoring detect meaningful triage errors.
import pytest
from sqlalchemy import select

from balagh.models import PolicyRule
from balagh.triage.workflow import TriageWorkflow
from evals.cases import load_corpus, load_policy
from evals.metrics import score_departments, score_duplicates, score_priorities
from evals.run import evaluate_case
from test_duplicates import MatchingEmbeddings
from test_triage import FixtureEvidence


def test_fixed_split_and_policy_snapshot_match_active_demo_rules(sessions):
    corpus = load_corpus()
    assert (len(corpus.tuning), len(corpus.final)) == (6, 24)
    assert not {case.id for case in corpus.tuning} & {case.id for case in corpus.final}

    policy = load_policy()
    with sessions() as session:
        rules = session.scalars(
            select(PolicyRule)
            .where(PolicyRule.active.is_(True))
            .order_by(PolicyRule.id)
        ).all()
        assert [(rule.document, rule.version) for rule in rules] == [
            (policy.document, policy.version)
        ] * len(policy.rules)
        assert [
            {
                "code": rule.code,
                "section": rule.section,
                "title": rule.title,
                "category": rule.category,
                "priority": rule.priority,
                "conditions": rule.conditions,
            }
            for rule in rules
        ] == [rule.model_dump() for rule in policy.rules]


def test_evidence_variants_use_the_same_rules_with_separate_photo_evidence():
    case = next(case for case in load_corpus().final if case.id == "F12")
    provider = FixtureEvidence(("water_leak", 2, "present"))
    result = evaluate_case(
        case,
        TriageWorkflow(provider),
        load_policy().policy_rules(),
        MatchingEmbeddings(),
    )

    assert [[excerpt.source for excerpt in run] for run in provider.received] == [
        ["description"],
        ["description", "photo"],
    ]
    assert (result.text.department, result.text.priority) == (None, None)
    assert (result.text_and_photo.department, result.text_and_photo.priority) == (
        "water",
        "medium",
    )
    assert result.text_and_photo.rule == "DEMO-WATER-LEAK"
    assert result.lexical_duplicates == result.hybrid_duplicates == []


@pytest.mark.parametrize(
    ("case_id", "incident", "expected_priority"),
    [("F03", "road_damage", "high"), ("F17", "water_leak", None)],
)
def test_photo_priority_requires_same_incident(case_id, incident, expected_priority):
    case = next(case for case in load_corpus().final if case.id == case_id)
    provider = FixtureEvidence(
        (incident, 1, "present"), ("school_access_blocked", 2, "present")
    )
    result = evaluate_case(
        case,
        TriageWorkflow(provider),
        load_policy().policy_rules(),
        MatchingEmbeddings(),
    )
    assert result.text_and_photo.priority == case.expected_priority == expected_priority
    if expected_priority is None:
        assert result.text_and_photo.rule is None
        assert "same incident" in result.text_and_photo.review_reason
    else:
        assert result.text_and_photo.rule == "DEMO-ROADS-SCHOOL"


def test_duplicate_metrics_include_a_true_match_a_miss_and_a_false_match():
    score = score_duplicates(
        [["A"], ["B"], [], []], [["A"], ["foo", "bar", "baz", "B"], ["C"], []]
    )
    assert score["cases"] == 4
    assert score["expected_duplicate_ids"] == 2
    assert score["found_duplicate_ids_at_3"] == 1
    assert score["no_duplicate_cases"] == 2
    assert score["false_match_cases"] == 1
    assert score["irrelevant_suggestions_at_3"] == 4


def test_priority_metrics_count_abstentions_and_urgent_errors():
    score = score_priorities(
        ["medium", None, "high", "critical", "low", "high", "low"],
        ["medium", None, None, "high", "critical", "high", "high"],
    )
    assert score["labeled_priorities"] == 6
    assert score["correct_priorities"] == 2
    assert score["exact_outcomes"] == 3
    assert score["abstentions"] == 2
    assert score["correct_abstentions"] == 1
    assert (score["missed_high"], score["missed_critical"]) == (1, 1)
    assert (score["unsupported_high"], score["unsupported_critical"]) == (1, 1)


def test_department_metrics_distinguish_wrong_routes_from_abstentions():
    assert score_departments(
        ["water", "roads", None, "roads"], ["water", "water", None, None]
    ) == {
        "cases": 4,
        "labeled_departments": 3,
        "correct_departments": 1,
        "wrong_departments": 1,
        "abstentions": 2,
        "correct_abstentions": 1,
    }
