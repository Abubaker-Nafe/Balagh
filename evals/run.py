# Run the same synthetic report cases through the configured evaluation pipeline and write comparable metrics.
import argparse
import hashlib
import json
import sys
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from time import sleep

import httpx

from balagh.config import Settings
from balagh.groq import GroqClient
from balagh.jobs import JobError
from balagh.models import PolicyRule
from balagh.triage.duplicates import (
    EMBEDDING_WEIGHT,
    MATCH_WINDOW,
    MAX_DISTANCE_METERS,
    MIN_TEXT_SIMILARITY,
    TOP_K_DUPLICATES,
    rank_candidates,
)
from balagh.triage.embeddings import (
    EMBEDDING_MODEL,
    EmbeddingProvider,
    EmbeddingUnavailable,
    FastEmbedProvider,
)
from balagh.triage.evidence import (
    TRIAGE_MAX_COMPLETION_TOKENS,
    TRIAGE_TEMPERATURE,
    EvidenceProvider,
    Excerpt,
    Finding,
    GroqEvidenceProvider,
    Observation,
)
from balagh.triage.workflow import TriageInput, TriageWorkflow
from evals.cases import (
    CASES_PATH,
    POLICY_PATH,
    EvaluationCase,
    fixture_reports,
    load_corpus,
    load_policy,
)
from evals.metrics import score_departments, score_duplicates, score_priorities


@dataclass(frozen=True)
class Prediction:
    department: str | None
    priority: str | None
    rule: str | None
    review_reason: str | None


@dataclass(frozen=True)
class CaseResult:
    case: EvaluationCase
    text: Prediction
    text_and_photo: Prediction
    lexical_duplicates: list[str]
    hybrid_duplicates: list[str]

    def as_record(self) -> dict:
        return {
            "id": self.case.id,
            "scenario": self.case.scenario,
            "expected": {
                "department": self.case.expected_department,
                "priority": self.case.expected_priority,
                "duplicates": self.case.expected_duplicates,
            },
            "category_department": self.case.submitted_category,
            "text": asdict(self.text),
            "text_and_photo": asdict(self.text_and_photo),
            "lexical_duplicates": self.lexical_duplicates,
            "hybrid_duplicates": self.hybrid_duplicates,
        }


class RetryingEvidence:
    def __init__(self, provider: EvidenceProvider) -> None:
        self.provider = provider
        self.requests = 0

    def extract(self, excerpts: list[Excerpt]) -> list[Finding]:
        for attempt in range(1, 4):
            self.requests += 1
            try:
                return self.provider.extract(excerpts)
            except JobError as error:
                if attempt == 3 or not error.retryable or error.retry_after > 60:
                    raise
                delay = max(5 * attempt, error.retry_after)
                print(f"{error}. Retrying in {delay} seconds.", file=sys.stderr)
                sleep(delay)
        raise AssertionError(
            "The retry loop must return evidence or raise its last error."
        )


def evidence_department(observations: list[Observation]) -> str | None:
    departments = [
        department
        for fact, department in (("road_damage", "roads"), ("water_leak", "water"))
        if {item.assessment for item in observations if item.fact == fact}
        == {"present"}
    ]
    return departments[0] if len(departments) == 1 else None


# Evaluate one report with the fixed policy and evidence configuration and collect its predicted outcomes.
def evaluate_case(
    case: EvaluationCase,
    workflow: TriageWorkflow,
    rules: list[PolicyRule],
    embeddings: EmbeddingProvider,
) -> CaseResult:
    report, history = fixture_reports(case)
    case_rules = {
        rule.id: rule
        for rule in rules
        if rule.active and rule.category in (None, case.submitted_category)
    }
    report_input = TriageInput(report, (), None, list(case_rules.values()), [])

    def run_triage(source: TriageInput) -> Prediction:
        result = workflow.run(source)
        rule = case_rules.get(result.policy_rule_id)
        return Prediction(
            evidence_department(result.observations),
            rule.priority if rule else None,
            rule.code if rule else None,
            result.review_reason,
        )

    confirmed_text = run_triage(report_input)
    text_and_photo = (
        run_triage(
            replace(report_input, photo_observations=((1, case.photo_observation),))
        )
        if case.photo_observation is not None
        else confirmed_text
    )
    prior_ids = {
        item.id: fixture.id for item, fixture in zip(history, case.history, strict=True)
    }
    baseline = rank_candidates(report, history)
    augmented = rank_candidates(report, history, embeddings)
    return CaseResult(
        case,
        confirmed_text,
        text_and_photo,
        [prior_ids[item.matched_report_id] for item in baseline],
        [prior_ids[item.matched_report_id] for item in augmented],
    )


# Aggregate case predictions into comparable routing, priority and duplicate metrics.
def summarize(results: list[CaseResult]) -> dict:
    departments = [item.case.expected_department for item in results]
    priorities = [item.case.expected_priority for item in results]
    duplicates = [item.case.expected_duplicates for item in results]
    return {
        "routing": {
            "category_mapping": score_departments(
                departments, [item.case.submitted_category for item in results]
            ),
            "text": score_departments(
                departments, [item.text.department for item in results]
            ),
            "text_and_photo": score_departments(
                departments, [item.text_and_photo.department for item in results]
            ),
        },
        "priority": {
            "text": score_priorities(
                priorities, [item.text.priority for item in results]
            ),
            "text_and_photo": score_priorities(
                priorities, [item.text_and_photo.priority for item in results]
            ),
        },
        "duplicates": {
            "lexical": score_duplicates(
                duplicates, [item.lexical_duplicates for item in results]
            ),
            "hybrid": score_duplicates(
                duplicates, [item.hybrid_duplicates for item in results]
            ),
        },
    }


# Select evaluation settings and write the synthetic result record for review.
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate Balagh on fixed synthetic reports."
    )
    parser.add_argument("--split", choices=("tuning", "final"), default="final")
    parser.add_argument(
        "--output", type=Path, help="Write the full results as a JSON file."
    )
    args = parser.parse_args()
    # These settings provide the Groq configuration. The runner uses in-memory fixtures.
    settings = Settings(database_url="")
    api_key = settings.groq_api_key.get_secret_value().strip()
    if not api_key:
        raise SystemExit("Set GROQ_API_KEY in your environment or .env.")
    corpus = load_corpus()
    policy = load_policy()
    cases = corpus.tuning if args.split == "tuning" else corpus.final
    rules = policy.policy_rules()

    try:
        embeddings = FastEmbedProvider(download=True)
        with httpx.Client() as client:
            provider = RetryingEvidence(
                GroqEvidenceProvider(
                    GroqClient(api_key, client), settings.groq_triage_model
                )
            )
            workflow = TriageWorkflow(provider)
            results = []
            for index, case in enumerate(cases, start=1):
                print(f"Evaluating {case.id} ({index}/{len(cases)})", file=sys.stderr)
                results.append(evaluate_case(case, workflow, rules, embeddings))
    except (JobError, EmbeddingUnavailable) as error:
        raise SystemExit(f"Evaluation incomplete. {error}") from None

    output = {
        "finished_at_utc": datetime.now(UTC).isoformat(),
        "fixture_revision": corpus.revision,
        "corpus_sha256": hashlib.sha256(CASES_PATH.read_bytes()).hexdigest(),
        "policy_version": policy.version,
        "policy_sha256": hashlib.sha256(POLICY_PATH.read_bytes()).hexdigest(),
        "split": args.split,
        "case_count": len(cases),
        "cases_with_photo_observations": sum(
            case.photo_observation is not None for case in cases
        ),
        "evidence": {
            "provider": "Groq",
            "model": settings.groq_triage_model,
            "temperature": TRIAGE_TEMPERATURE,
            "max_completion_tokens": TRIAGE_MAX_COMPLETION_TOKENS,
            "request_attempts": provider.requests,
        },
        "duplicate_ranking": {
            "model": EMBEDDING_MODEL,
            "fastembed_version": version("fastembed"),
            "onnxruntime_version": version("onnxruntime"),
            "embedding_weight": EMBEDDING_WEIGHT,
            "max_age_hours": MATCH_WINDOW.total_seconds() / 3600,
            "max_distance_meters": MAX_DISTANCE_METERS,
            "minimum_text_score": MIN_TEXT_SIMILARITY,
            "top_k": TOP_K_DUPLICATES,
        },
        "scores": summarize(results),
        "cases": [item.as_record() for item in results],
    }
    data = json.dumps(output, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(data, encoding="utf-8")
        print(json.dumps(output["scores"], indent=2))
        print(f"Saved {len(cases)} case results to {args.output}.")
    else:
        sys.stdout.write(data)


if __name__ == "__main__":
    main()
