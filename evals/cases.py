# Load the fixed evaluation corpus, policy snapshot and representative earlier reports used by the triage experiments.
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from balagh.models import DEMO_MUNICIPALITY, PolicyRule, Report
from balagh.triage.evidence import Fact

Category = Literal["roads", "water"]
Priority = Literal["low", "medium", "high", "critical"]
Split = Literal["tuning", "final"]

FIXTURES_DIR = Path(__file__).with_name("fixtures")
CASES_PATH = FIXTURES_DIR / "cases.v1.json"
POLICY_PATH = FIXTURES_DIR / "policy.v1.json"
REFERENCE_TIME = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE_LATITUDE = 31.53
BASE_LONGITUDE = 35.09
METERS_PER_DEGREE = 111_195


class EarlierReport(BaseModel):
    id: str
    description: str
    category: Category
    age_minutes: int = Field(ge=0)
    offset_meters: int
    repaired_minutes_before: int | None = Field(default=None, ge=0)
    municipality_id: str = DEMO_MUNICIPALITY

    @model_validator(mode="after")
    def validate_repair_time(self) -> Self:
        if (
            self.repaired_minutes_before is not None
            and self.repaired_minutes_before > self.age_minutes
        ):
            raise ValueError("A repair must follow the earlier report.")
        return self


class EvaluationCase(BaseModel):
    id: str
    scenario: str
    submitted_category: Category
    description: str = Field(min_length=1)
    photo_observation: str | None = None
    expected_department: Category | None
    expected_priority: Priority | None
    expected_duplicates: list[str]
    history: list[EarlierReport]

    @model_validator(mode="after")
    def validate_duplicate_labels(self) -> Self:
        history_ids = {report.id for report in self.history}
        if len(history_ids) != len(self.history):
            raise ValueError("Earlier report IDs must be unique.")
        expected = set(self.expected_duplicates)
        if (
            len(expected) != len(self.expected_duplicates)
            or not expected <= history_ids
        ):
            raise ValueError(
                "Expected duplicates must identify distinct earlier reports."
            )
        return self


class Corpus(BaseModel):
    revision: str
    tuning: list[EvaluationCase]
    final: list[EvaluationCase]

    @model_validator(mode="after")
    def validate_splits(self) -> Self:
        cases = [*self.tuning, *self.final]
        ids = [case.id for case in cases]
        history_ids = [report.id for case in cases for report in case.history]
        if len(set(ids + history_ids)) != len(ids + history_ids):
            raise ValueError(
                "Case and prior report IDs must be unique across the two splits."
            )
        return self


class RuleFixture(BaseModel):
    code: str
    section: str
    title: str
    category: Category | None
    priority: Priority
    conditions: list[Fact]


class PolicyFixture(BaseModel):
    document: str
    version: str
    rules: list[RuleFixture]

    def policy_rules(self) -> list[PolicyRule]:
        return [
            PolicyRule(
                id=index,
                version=self.version,
                document=self.document,
                active=True,
                **rule.model_dump(),
            )
            for index, rule in enumerate(self.rules, start=1)
        ]


# Validate the versioned synthetic cases and their expected outcomes.
def load_corpus() -> Corpus:
    return Corpus.model_validate_json(CASES_PATH.read_bytes())


# Load the frozen policy rules used in both evaluation runs.
def load_policy() -> PolicyFixture:
    return PolicyFixture.model_validate_json(POLICY_PATH.read_bytes())


# Convert the corpus's earlier-report data into inputs accepted by the duplicate stage.
def fixture_reports(case: EvaluationCase) -> tuple[Report, list[Report]]:
    report = Report(
        id=len(case.history) + 1,
        municipality_id=DEMO_MUNICIPALITY,
        version=1,
        category=case.submitted_category,
        description=case.description,
        created_at=REFERENCE_TIME,
        latitude=BASE_LATITUDE,
        longitude=BASE_LONGITUDE,
    )
    history = [
        Report(
            id=index,
            municipality_id=earlier.municipality_id,
            version=1,
            category=earlier.category,
            description=earlier.description,
            created_at=REFERENCE_TIME - timedelta(minutes=earlier.age_minutes),
            repaired_at=(
                REFERENCE_TIME - timedelta(minutes=earlier.repaired_minutes_before)
                if earlier.repaired_minutes_before is not None
                else None
            ),
            latitude=BASE_LATITUDE + earlier.offset_meters / METERS_PER_DEGREE,
            longitude=BASE_LONGITUDE,
        )
        for index, earlier in enumerate(case.history, start=1)
    ]
    return report, history
