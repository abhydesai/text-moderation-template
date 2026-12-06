"""The command line, and the one place the parts are put together."""

import argparse
import dataclasses
import json
import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TextIO

from text_moderation.evaluate_thresholds import (
    LabelledItem,
    count_errors,
    evaluate_policy,
    load_labelled_items,
    load_saved_scores,
    refuse_labels_the_policy_lacks,
)
from text_moderation.moderation_pipeline import (
    ModerationPipeline,
    refuse_a_policy_for_another_classifier,
)
from text_moderation.moderation_records import ModerationRecords
from text_moderation.moderation_types import (
    AuditEntry,
    Classifier,
    ClassifierError,
    ClassifierNotSetUp,
    ConflictingItem,
    InvalidItem,
    InvalidPolicy,
    InvalidReview,
    Policy,
    PolicyMismatch,
    ReviewItem,
    ReviewNotPending,
    StoreBusy,
    TextItem,
    Verdict,
)
from text_moderation.normalise_text import normalise_text
from text_moderation.openai_moderation_classifier import (
    OpenAIModerationClassifier,
    build_openai_client,
)
from text_moderation.sqlite_moderation_store import SqliteModerationStore
from text_moderation.threshold_policy import load_policy

_EVALUATION_COMMANDS = ("evaluate", "score-labelled-set")
_LABELLED_ITEMS = Path("evaluation/labelled_items.jsonl")
_SAVED_SCORES = Path("evaluation/saved_scores.jsonl")


class MissingSetting(Exception):
    """The environment lacks a variable the command needs."""


class InvalidEvaluation(Exception):
    """An evaluation file or argument cannot be used, or an item was not scored."""


# What a command can refuse. Each is printed as an error, and the command returns 1.
_REFUSALS = (
    ClassifierNotSetUp,
    ConflictingItem,
    InvalidEvaluation,
    InvalidItem,
    InvalidPolicy,
    InvalidReview,
    MissingSetting,
    PolicyMismatch,
    ReviewNotPending,
    StoreBusy,
)


def run(
    argv: Sequence[str],
    environ: Mapping[str, str],
    stdin: TextIO,
    stdout: TextIO,
    classifier: Classifier | None = None,
) -> int:
    """Run one command and print its result as JSON. Return 0, or 1 for a refusal.

    A test passes a classifier. Without one, the OpenAI classifier is built.
    """
    arguments = _parser().parse_args(argv)
    try:
        if arguments.command in _EVALUATION_COMMANDS:
            printed = _evaluation_output(arguments, environ, classifier)
        else:
            printed = _stored_output(arguments, environ, stdin, classifier)
    except _REFUSALS as refusal:
        _print_json({"error": type(refusal).__name__, "message": str(refusal)}, stdout)
        return 1
    _print_json(printed, stdout)
    return 0


def main() -> int:
    """Run the command the shell gave, with the process's environment and streams."""
    return run(sys.argv[1:], os.environ, sys.stdin, sys.stdout)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="text-moderation")
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit", help="score the text on standard input")
    submit.add_argument("--id", required=True)
    submit.add_argument("--author", required=True)
    submit.add_argument("--context", required=True)
    retry_held = commands.add_parser("retry-held", help="score held items again")
    retry_held.add_argument("--limit", type=_at_least_one, required=True)
    queue = commands.add_parser("queue", help="list the items waiting for review")
    queue.add_argument("--limit", type=_at_least_one, required=True)
    review = commands.add_parser("review", help="record a reviewer's allow or block")
    review.add_argument("id")
    review.add_argument("--reviewer", required=True)
    review.add_argument("--verdict", type=Verdict, required=True)
    review.add_argument("--note")
    history = commands.add_parser("history", help="print an item's audit entries")
    history.add_argument("id")
    evaluate = commands.add_parser("evaluate", help="count a policy's errors")
    evaluate.add_argument("--category")
    evaluate.add_argument("--thresholds", type=_thresholds)
    score = commands.add_parser("score-labelled-set", help="save the set's scores")
    for command in (evaluate, score):
        command.add_argument("--labelled", type=Path, default=_LABELLED_ITEMS)
        command.add_argument("--scores", type=Path, default=_SAVED_SCORES)
    return parser


def _thresholds(text: str) -> list[float]:
    numbers = [float(part) for part in text.split(",")]
    if not all(math.isfinite(number) and 0 <= number <= 1 for number in numbers):
        raise argparse.ArgumentTypeError("has a value that is not from 0 to 1")
    return numbers


def _at_least_one(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("is below 1")
    return number


def _stored_output(
    arguments: argparse.Namespace,
    environ: Mapping[str, str],
    stdin: TextIO,
    classifier: Classifier | None,
) -> object:
    store = SqliteModerationStore(_setting(environ, "MODERATION_DATABASE"))
    try:
        result = _result_of(arguments, environ, stdin, store, classifier)
    finally:
        store.close()
    if isinstance(result, list):
        return [dataclasses.asdict(one) for one in result]
    return dataclasses.asdict(result)


def _result_of(
    arguments: argparse.Namespace,
    environ: Mapping[str, str],
    stdin: TextIO,
    store: SqliteModerationStore,
    classifier: Classifier | None,
) -> AuditEntry | list[AuditEntry] | list[ReviewItem]:
    """The command's result. Only `submit` and `retry-held` read the policy and key."""
    records = ModerationRecords(store)
    if arguments.command == "queue":
        return records.pending_reviews(arguments.limit)
    if arguments.command == "review":
        return records.review(
            arguments.id, arguments.reviewer, arguments.verdict, arguments.note
        )
    if arguments.command == "history":
        return records.history(arguments.id)
    pipeline = _pipeline(environ, store, classifier)
    if arguments.command == "retry-held":
        return pipeline.retry_held(arguments.limit)
    item = TextItem(arguments.id, stdin.read(), arguments.author, arguments.context)
    return pipeline.submit(item)


def _pipeline(
    environ: Mapping[str, str],
    store: SqliteModerationStore,
    classifier: Classifier | None,
) -> ModerationPipeline:
    policy = load_policy(Path(_setting(environ, "MODERATION_POLICY")))
    if classifier is None:
        classifier = _openai_classifier(policy, environ)
    return ModerationPipeline(classifier, policy, store)


def _openai_classifier(policy: Policy, environ: Mapping[str, str]) -> Classifier:
    key = environ.get("OPENAI_API_KEY", "")
    return OpenAIModerationClassifier(policy.model, lambda: build_openai_client(key))


def _evaluation_output(
    arguments: argparse.Namespace,
    environ: Mapping[str, str],
    classifier: Classifier | None,
) -> object:
    """What `evaluate` or `score-labelled-set` prints. Neither opens the database."""
    policy = load_policy(Path(_setting(environ, "MODERATION_POLICY")))
    labelled = _with_evaluation_files(lambda: load_labelled_items(arguments.labelled))
    if arguments.command == "score-labelled-set":
        if classifier is None:
            classifier = _openai_classifier(policy, environ)
        return _scored_and_saved(arguments, labelled, policy, classifier)
    category, thresholds = arguments.category, arguments.thresholds
    if (category is None) != (thresholds is None):
        raise InvalidEvaluation("`--category` and `--thresholds` go together")
    if category is not None and category not in policy.thresholds:
        raise InvalidEvaluation(f"the policy has no category `{category}`")
    saved = _with_evaluation_files(
        lambda: load_saved_scores(arguments.scores, labelled, policy)
    )
    if category is None:
        return dataclasses.asdict(evaluate_policy(labelled, saved, policy))
    return [
        dataclasses.asdict(count_errors(labelled, saved, category, one, "candidate"))
        for one in thresholds
    ]


def _scored_and_saved(
    arguments: argparse.Namespace,
    labelled: Sequence[LabelledItem],
    policy: Policy,
    classifier: Classifier,
) -> object:
    """Score the labelled set and save the scores."""
    # Both are checked before the first item is sent, and again when the saved
    # scores are read back.
    refuse_a_policy_for_another_classifier(policy, classifier)
    _with_evaluation_files(lambda: refuse_labels_the_policy_lacks(labelled, policy))
    lines = [_scored_line(item, classifier) for item in labelled]
    _with_evaluation_files(
        lambda: _save_scores(lines, arguments.scores, labelled, policy)
    )
    return {"scored": len(lines), "saved_to": str(arguments.scores)}


def _with_evaluation_files[Result](step: Callable[[], Result]) -> Result:
    """Run a step that reads or writes an evaluation file. Its failure is a refusal."""
    try:
        return step()
    except (OSError, ValueError) as error:
        raise InvalidEvaluation(str(error)) from error


def _scored_line(item: LabelledItem, classifier: Classifier) -> dict[str, object]:
    """One line of the saved scores: the scores of the item's normalised text."""
    try:
        scores = classifier.score(normalise_text(item.text))
    except ClassifierError as error:
        failed = type(error).__name__
    else:
        return {
            "item_id": item.item_id,
            "classifier": classifier.name,
            "model_asked": classifier.model,
            "model_reported": scores.model_reported,
            "scores": dict(scores.by_category),
        }
    # Raised outside the handler and without the classifier's reason, which may quote
    # the key. An error of another class from a classifier is left out on purpose:
    # it ends the command with a traceback.
    raise InvalidEvaluation(f"`{item.item_id}` was not scored: {failed}")


def _save_scores(
    lines: Sequence[Mapping[str, object]],
    path: Path,
    labelled: Sequence[LabelledItem],
    policy: Policy,
) -> None:
    """Write the scores, unless `load_saved_scores` would refuse them."""
    unchecked = path.with_name(path.name + ".unchecked")
    try:
        unchecked.write_text(
            "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
        )
        load_saved_scores(unchecked, labelled, policy)
        unchecked.replace(path)
    finally:
        # Left out on purpose: an `.unchecked` file that was there before and could not
        # be written over is deleted too. Only this command makes that file.
        unchecked.unlink(missing_ok=True)


def _setting(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name)
    if not value:
        raise MissingSetting(f"`{name}` is not set")
    return value


def _print_json(value: object, stdout: TextIO) -> None:
    # A time is printed as ISO 8601 text.
    json.dump(value, stdout, indent=2, default=datetime.isoformat)
    stdout.write("\n")


if __name__ == "__main__":
    sys.exit(main())
