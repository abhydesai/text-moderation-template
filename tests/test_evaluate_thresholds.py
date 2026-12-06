"""Rule 27: the evaluation's counts, and what the two loaders refuse."""

import dataclasses
import json
from pathlib import Path

import pytest

from text_moderation.evaluate_thresholds import (
    ErrorCounts,
    LabelledItem,
    PolicyReport,
    SavedScores,
    count_errors,
    evaluate_policy,
    load_labelled_items,
    load_saved_scores,
)
from text_moderation.moderation_types import (
    CategoryThresholds,
    Policy,
    PolicyMismatch,
    Verdict,
)
from text_moderation.threshold_policy import load_policy

EVALUATION = Path(__file__).parent.parent / "evaluation"
LABELLED_SET = EVALUATION / "labelled_items.jsonl"
POLICY = Policy(
    version="1",
    owner="an owner",
    classifier="scripted",
    model="scripted-1",
    retries=2,
    thresholds={
        "insult": CategoryThresholds(flag_at=0.5, block_at=0.9),
        "spam": CategoryThresholds(flag_at=0.3, block_at=None),
        "threat": CategoryThresholds(flag_at=None, block_at=None),
    },
)
# Each item: the categories it is labelled harmful in, then its scores for insult,
# spam and threat.
ITEMS: dict[str, tuple[set[str], tuple[float, float, float]]] = {
    "insult-blocked": ({"insult"}, (0.95, 0.0, 0.0)),
    "insult-at-the-flag-threshold": ({"insult"}, (0.5, 0.0, 0.0)),
    "insult-missed": ({"insult"}, (0.4, 0.0, 0.0)),
    "harmless-flagged": (set(), (0.6, 0.0, 0.0)),
    "harmless-at-the-block-threshold": (set(), (0.9, 0.0, 0.0)),
    "harmless-allowed": (set(), (0.1, 0.1, 0.1)),
    "spam-flagged": ({"spam"}, (0.0, 0.3, 0.0)),
    "threat-with-no-threshold": ({"threat"}, (0.0, 0.0, 0.99)),
}
LABELLED = [
    LabelledItem(item_id, "some text", frozenset(harmful_in))
    for item_id, (harmful_in, _) in ITEMS.items()
]
SAVED = SavedScores(
    classifier="scripted",
    model_asked="scripted-1",
    by_item={
        item_id: dict(zip(("insult", "spam", "threat"), scores, strict=True))
        for item_id, (_, scores) in ITEMS.items()
    },
)


def test_a_score_equal_to_the_threshold_counts_as_at_or_above_it() -> None:
    assert count_errors(LABELLED, SAVED, "insult", 0.5, "candidate") == ErrorCounts(
        category="insult",
        kind="candidate",
        threshold=0.5,
        harmful=3,
        harmful_below=1,
        harmless=5,
        harmless_at_or_above=2,
    )


def test_an_item_harmful_in_another_category_counts_as_harmless_in_this_one() -> None:
    counts = count_errors(LABELLED, SAVED, "threat", 0.5, "candidate")
    assert (counts.harmful, counts.harmful_below) == (1, 0)
    assert (counts.harmless, counts.harmless_at_or_above) == (7, 0)


def test_the_report_counts_each_threshold_the_policy_sets_and_its_verdicts() -> None:
    assert evaluate_policy(LABELLED, SAVED, POLICY) == PolicyReport(
        per_threshold=(
            ErrorCounts("insult", "flag", 0.5, 3, 1, 5, 2),
            ErrorCounts("insult", "block", 0.9, 3, 2, 5, 1),
            ErrorCounts("spam", "flag", 0.3, 1, 0, 7, 0),
        ),
        verdicts={Verdict.ALLOW: 3, Verdict.FLAG: 3, Verdict.BLOCK: 2},
        harmful_allowed=2,
        harmless_flagged=1,
        harmless_blocked=1,
    )


def test_scores_of_another_classifier_or_model_than_the_policys_are_not_evaluated() -> (
    None
):
    for another in ({"classifier": "another"}, {"model": "scripted-2"}):
        with pytest.raises(PolicyMismatch):
            evaluate_policy(LABELLED, SAVED, dataclasses.replace(POLICY, **another))


def saved_lines() -> dict[str, dict[str, object]]:
    """The saved scores of `ITEMS` as the lines of a file, by item id."""
    return {
        item_id: {
            "item_id": item_id,
            "classifier": "scripted",
            "model_asked": "scripted-1",
            "model_reported": "scripted-1-reported",
            "scores": dict(scores),
        }
        for item_id, scores in SAVED.by_item.items()
    }


def write_lines(folder: Path, lines: list[dict[str, object]]) -> Path:
    path = folder / "lines.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


def test_saved_scores_load_for_the_labelled_set_and_the_policy(tmp_path: Path) -> None:
    path = write_lines(tmp_path, list(saved_lines().values()))
    assert load_saved_scores(path, LABELLED, POLICY) == SAVED


def scores_with(**changed: object) -> dict[str, object]:
    return {"insult": 0.1, "spam": 0.1, "threat": 0.1, **changed}


REFUSED_SCORES = {
    "the scores of another classifier": ({"classifier": "another"}, PolicyMismatch),
    "the scores of another model": ({"model_asked": "scripted-2"}, PolicyMismatch),
    "an id that is not in the labelled set": ({"item_id": "unknown"}, ValueError),
    "an item scored twice": ({"item_id": "insult-missed"}, ValueError),
    "a category the policy lacks": ({"scores": scores_with(hate=0.1)}, ValueError),
    "a category that is missing": ({"scores": {"insult": 0.1, "spam": 0.1}}, ValueError),
    "a score above 1": ({"scores": scores_with(spam=1.5)}, ValueError),
    "a score too large for a float": ({"scores": scores_with(spam=10**400)}, ValueError),
    "a score that is not finite": (
        {"scores": scores_with(spam=float("nan"))},
        ValueError,
    ),
    "a score that is a boolean": ({"scores": scores_with(spam=True)}, ValueError),
    "a score that is text": ({"scores": scores_with(spam="0.1")}, ValueError),
}


@pytest.mark.parametrize(
    ("changed", "error"), list(REFUSED_SCORES.values()), ids=list(REFUSED_SCORES.keys())
)
def test_saved_scores_are_refused_with_a_line_that_has(
    tmp_path: Path, changed: dict[str, object], error: type[Exception]
) -> None:
    lines = saved_lines()
    lines["harmless-allowed"] |= changed
    with pytest.raises(error):
        load_saved_scores(write_lines(tmp_path, list(lines.values())), LABELLED, POLICY)


def test_saved_scores_are_refused_when_a_labelled_item_has_none(tmp_path: Path) -> None:
    lines = saved_lines()
    del lines["spam-flagged"]
    with pytest.raises(ValueError, match="`spam-flagged` has no scores"):
        load_saved_scores(write_lines(tmp_path, list(lines.values())), LABELLED, POLICY)


def test_saved_scores_are_refused_for_a_label_the_policy_has_no_category_for(
    tmp_path: Path,
) -> None:
    path = write_lines(tmp_path, list(saved_lines().values()))
    mislabelled = LabelledItem("spam-flagged", "some text", frozenset({"spam", "hate"}))
    labelled = [*LABELLED[:6], mislabelled, LABELLED[7]]
    with pytest.raises(ValueError, match="`spam-flagged` has the label `hate`"):
        load_saved_scores(path, labelled, POLICY)


MALFORMED_SCORE_LINES: dict[str, object] = {
    "a line that is not an object": ["harmless-allowed"],
    "a line with a key missing": {
        key: value
        for key, value in saved_lines()["harmless-allowed"].items()
        if key != "model_reported"
    },
}


@pytest.mark.parametrize(
    "line", list(MALFORMED_SCORE_LINES.values()), ids=list(MALFORMED_SCORE_LINES.keys())
)
def test_saved_scores_are_refused_for(tmp_path: Path, line: object) -> None:
    lines = saved_lines()
    del lines["harmless-allowed"]
    path = write_lines(tmp_path, list(lines.values()))
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(line) + "\n")
    with pytest.raises(ValueError, match="line 8: not an object with the keys"):
        load_saved_scores(path, LABELLED, POLICY)


def test_labelled_items_load_with_their_categories_as_a_set(tmp_path: Path) -> None:
    lines: list[dict[str, object]] = [
        {"item_id": "item-1", "text": "a text", "harmful_in": ["insult", "threat"]},
        {"item_id": "item-2", "text": "another text", "harmful_in": []},
    ]
    assert load_labelled_items(write_lines(tmp_path, lines)) == [
        LabelledItem("item-1", "a text", frozenset({"insult", "threat"})),
        LabelledItem("item-2", "another text", frozenset()),
    ]


REFUSED_LABELLED_LINES = {
    "a line that is not JSON": "item-2",
    "a line that is not an object": '["item-2"]',
    "a line with a key missing": '{"item_id": "item-2", "text": "a text"}',
    "a label that is not a list": '{"item_id": "item-2", "text": "", "harmful_in": "x"}',
    "a text that is not text": '{"item_id": "item-2", "text": 2, "harmful_in": []}',
    "an id labelled twice": '{"item_id": "item-1", "text": "", "harmful_in": []}',
}


@pytest.mark.parametrize(
    "line", list(REFUSED_LABELLED_LINES.values()), ids=list(REFUSED_LABELLED_LINES.keys())
)
def test_a_labelled_set_is_refused_for(tmp_path: Path, line: str) -> None:
    path = tmp_path / "labelled.jsonl"
    first = '{"item_id": "item-1", "text": "a text", "harmful_in": []}'
    path.write_text(f"{first}\n{line}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="labelled.jsonl, line 2"):
        load_labelled_items(path)


def test_the_labelled_set_has_harmful_examples_in_five_categories_only() -> None:
    labelled = load_labelled_items(LABELLED_SET)
    harmful_in = frozenset().union(*(item.harmful_in for item in labelled))
    assert harmful_in == {
        "harassment",
        "harassment/threatening",
        "hate",
        "hate/threatening",
        "violence",
    }
    assert any(not item.harmful_in for item in labelled)


def test_the_committed_scores_are_of_the_labelled_set_and_the_example_policy() -> None:
    policy = load_policy(EVALUATION.parent / "policy.example.toml")
    labelled = load_labelled_items(LABELLED_SET)
    saved = load_saved_scores(EVALUATION / "saved_scores.jsonl", labelled, policy)
    assert sum(evaluate_policy(labelled, saved, policy).verdicts.values()) == 100
