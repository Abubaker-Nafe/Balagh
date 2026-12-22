# Score department, priority and duplicate predictions against expected fixture labels, including abstentions and errors.
from balagh.models import PRIORITIES
from balagh.triage.duplicates import TOP_K_DUPLICATES


def score_departments(
    expected: list[str | None], predicted: list[str | None]
) -> dict[str, int]:
    pairs = list(zip(expected, predicted, strict=True))
    return {
        "cases": len(pairs),
        "labeled_departments": sum(label is not None for label, _ in pairs),
        "correct_departments": sum(
            label is not None and answer == label for label, answer in pairs
        ),
        "wrong_departments": sum(
            answer is not None and answer != label for label, answer in pairs
        ),
        "abstentions": sum(answer is None for _, answer in pairs),
        "correct_abstentions": sum(
            label is None and answer is None for label, answer in pairs
        ),
    }


def score_priorities(
    expected: list[str | None], predicted: list[str | None]
) -> dict[str, int]:
    pairs = list(zip(expected, predicted, strict=True))
    ranks = {priority: index for index, priority in enumerate(PRIORITIES)}
    ranks[None] = -1
    result = {
        "cases": len(pairs),
        "labeled_priorities": sum(label is not None for label, _ in pairs),
        "correct_priorities": sum(
            label is not None and answer == label for label, answer in pairs
        ),
        "exact_outcomes": sum(answer == label for label, answer in pairs),
        "abstentions": sum(answer is None for _, answer in pairs),
        "correct_abstentions": sum(
            label is None and answer is None for label, answer in pairs
        ),
    }
    for urgent in ("high", "critical"):
        result[f"expected_{urgent}"] = expected.count(urgent)
        result[f"missed_{urgent}"] = sum(
            label == urgent and ranks[answer] < ranks[urgent] for label, answer in pairs
        )
        result[f"unsupported_{urgent}"] = sum(
            answer == urgent and ranks[label] < ranks[urgent] for label, answer in pairs
        )
    return result


def score_duplicates(
    expected: list[list[str]], predicted: list[list[str]]
) -> dict[str, int]:
    pairs = [
        (set(label), set(answer[:TOP_K_DUPLICATES]))
        for label, answer in zip(expected, predicted, strict=True)
    ]
    return {
        "cases": len(pairs),
        "duplicate_cases": sum(bool(label) for label, _ in pairs),
        "expected_duplicate_ids": sum(len(label) for label, _ in pairs),
        "found_duplicate_ids_at_3": sum(len(label & answer) for label, answer in pairs),
        "no_duplicate_cases": sum(not label for label, _ in pairs),
        "false_match_cases": sum(not label and bool(answer) for label, answer in pairs),
        "irrelevant_suggestions_at_3": sum(
            len(answer - label) for label, answer in pairs
        ),
    }
