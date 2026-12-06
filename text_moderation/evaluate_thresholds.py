"""Evaluates a policy's thresholds on a labelled set, from saved scores."""

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from text_moderation.moderation_types import Policy, PolicyMismatch, Verdict
from text_moderation.threshold_policy import decide

ThresholdKind = Literal["flag", "block", "candidate"]

_LABELLED_ITEM_KEYS = ("item_id", "text", "harmful_in")
_SAVED_SCORES_KEYS = ("item_id", "classifier", "model_asked", "model_reported", "scores")


@dataclass(frozen=True)
class LabelledItem:
    """A text and the categories it is harmful in. Harmless text has none."""

    item_id: str
    text: str
    harmful_in: frozenset[str]


@dataclass(frozen=True)
class SavedScores:
    """The scores one classifier gave each labelled item, and the model asked for."""

    classifier: str
    model_asked: str
    by_item: Mapping[str, Mapping[str, float]]


@dataclass(frozen=True)
class ErrorCounts:
    """One category's two errors at one threshold.

    Harmless means not labelled harmful in this category, whatever the other labels.
    """

    category: str
    kind: ThresholdKind
    threshold: float
    harmful: int
    harmful_below: int
    harmless: int
    harmless_at_or_above: int


@dataclass(frozen=True)
class PolicyReport:
    """What a policy does to the labelled set.

    `per_threshold` has one entry per threshold the policy sets, by category, flag
    before block. The last three counts are of whole items: one with any label, or
    with none.
    """

    per_threshold: tuple[ErrorCounts, ...]
    verdicts: Mapping[Verdict, int]
    harmful_allowed: int
    harmless_flagged: int
    harmless_blocked: int


def load_labelled_items(path: Path) -> list[LabelledItem]:
    """Read the labelled set, one JSON object per line, or raise `ValueError`."""
    items: dict[str, LabelledItem] = {}
    for where, line in _json_objects(path, _LABELLED_ITEM_KEYS):
        item_id = _text(where, line, "item_id")
        if item_id in items:
            raise ValueError(f"{where}: the item `{item_id}` is labelled twice")
        harmful_in = _category_names(where, line["harmful_in"])
        items[item_id] = LabelledItem(item_id, _text(where, line, "text"), harmful_in)
    return list(items.values())


def load_saved_scores(
    path: Path, labelled: Sequence[LabelledItem], policy: Policy
) -> SavedScores:
    """Read the labelled set's saved scores, checked against the set and the policy.

    Raises `PolicyMismatch` for scores of another classifier or model, and
    `ValueError` for a label the policy has no category for or a file that does not
    score each labelled item once.
    """
    refuse_labels_the_policy_lacks(labelled, policy)
    labelled_ids = {item.item_id for item in labelled}
    by_item: dict[str, Mapping[str, float]] = {}
    for where, line in _json_objects(path, _SAVED_SCORES_KEYS):
        _refuse_scores_the_policy_is_not_for(where, line, policy)
        item_id = _text(where, line, "item_id")
        if item_id not in labelled_ids:
            raise ValueError(f"{where}: `{item_id}` is not in the labelled set")
        if item_id in by_item:
            raise ValueError(f"{where}: the item `{item_id}` is scored twice")
        by_item[item_id] = _scores(where, line["scores"], policy)
    for unscored in sorted(labelled_ids - by_item.keys()):
        raise ValueError(f"{path.name}: the item `{unscored}` has no scores")
    return SavedScores(policy.classifier, policy.model, by_item)


def refuse_labels_the_policy_lacks(
    labelled: Sequence[LabelledItem], policy: Policy
) -> None:
    """Raise `ValueError` for a label that is not one of the policy's categories."""
    for item in labelled:
        for label in sorted(item.harmful_in - policy.thresholds.keys()):
            raise ValueError(
                f"the item `{item.item_id}` has the label `{label}`, "
                "which is not a category of the policy"
            )


def count_errors(
    labelled: Sequence[LabelledItem],
    saved: SavedScores,
    category: str,
    threshold: float,
    kind: ThresholdKind,
) -> ErrorCounts:
    """Count the harmful items below a threshold and the harmless ones at or above."""
    harmful = [item for item in labelled if category in item.harmful_in]
    harmless = [item for item in labelled if category not in item.harmful_in]

    def score(item: LabelledItem) -> float:
        return saved.by_item[item.item_id][category]

    return ErrorCounts(
        category=category,
        kind=kind,
        threshold=threshold,
        harmful=len(harmful),
        harmful_below=sum(score(item) < threshold for item in harmful),
        harmless=len(harmless),
        harmless_at_or_above=sum(score(item) >= threshold for item in harmless),
    )


def evaluate_policy(
    labelled: Sequence[LabelledItem], saved: SavedScores, policy: Policy
) -> PolicyReport:
    """Count the errors of each threshold the policy sets, and its verdicts.

    Raises `PolicyMismatch` for scores of another classifier or model than the policy's.
    """
    if (saved.classifier, saved.model_asked) != (policy.classifier, policy.model):
        raise PolicyMismatch(
            f"the scores are of `{saved.classifier}` and `{saved.model_asked}`, "
            f"and the policy's are `{policy.classifier}` and `{policy.model}`"
        )
    per_threshold: list[ErrorCounts] = []
    for category, thresholds in sorted(policy.thresholds.items()):
        if thresholds.flag_at is not None:
            flag = count_errors(labelled, saved, category, thresholds.flag_at, "flag")
            per_threshold.append(flag)
        if thresholds.block_at is not None:
            block = count_errors(labelled, saved, category, thresholds.block_at, "block")
            per_threshold.append(block)
    decided = [
        (bool(item.harmful_in), decide(saved.by_item[item.item_id], policy)[0])
        for item in labelled
    ]

    def count(verdict: Verdict, harmful: bool) -> int:
        return decided.count((harmful, verdict))

    return PolicyReport(
        per_threshold=tuple(per_threshold),
        verdicts={
            verdict: count(verdict, harmful=True) + count(verdict, harmful=False)
            for verdict in (Verdict.ALLOW, Verdict.FLAG, Verdict.BLOCK)
        },
        harmful_allowed=count(Verdict.ALLOW, harmful=True),
        harmless_flagged=count(Verdict.FLAG, harmful=False),
        harmless_blocked=count(Verdict.BLOCK, harmful=False),
    )


def _json_objects(
    path: Path, keys: tuple[str, ...]
) -> Iterator[tuple[str, dict[str, object]]]:
    """Each line's place in the file and its JSON object, which has every key."""
    with path.open(encoding="utf-8") as file:
        for number, line in enumerate(file, start=1):
            where = f"{path.name}, line {number}"
            try:
                value = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{where}: not valid JSON") from error
            if not isinstance(value, dict) or any(key not in value for key in keys):
                raise ValueError(f"{where}: not an object with the keys {list(keys)}")
            yield where, value


def _text(where: str, line: Mapping[str, object], key: str) -> str:
    value = line[key]
    if isinstance(value, str):
        return value
    # A wrong value in a file is a `ValueError`, as the spec gives for the two loaders.
    raise ValueError(f"{where}: `{key}` is not text")


def _category_names(where: str, value: object) -> frozenset[str]:
    names = value if isinstance(value, list) else [None]
    if not all(isinstance(name, str) for name in names):
        raise ValueError(f"{where}: `harmful_in` is not a list of category names")
    return frozenset(names)


def _refuse_scores_the_policy_is_not_for(
    where: str, line: Mapping[str, object], policy: Policy
) -> None:
    asked = {"classifier": policy.classifier, "model_asked": policy.model}
    for key, expected in asked.items():
        if line[key] != expected:
            raise PolicyMismatch(
                f"{where}: `{key}` is `{line[key]}`, and the policy's is `{expected}`"
            )


def _scores(where: str, value: object, policy: Policy) -> dict[str, float]:
    if not isinstance(value, dict) or value.keys() != policy.thresholds.keys():
        raise ValueError(f"{where}: the categories scored are not exactly the policy's")
    for category, score in value.items():
        # A number that is not finite is not from 0 to 1 either, and the comparison
        # also takes an integer too large for a float.
        if (
            isinstance(score, bool)
            or not isinstance(score, int | float)
            or not 0 <= score <= 1
        ):
            raise ValueError(
                f"{where}: the score of `{category}` is not a finite number from 0 to 1"
            )
    return {category: float(score) for category, score in value.items()}
