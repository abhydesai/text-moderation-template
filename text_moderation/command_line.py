"""The command line, and the one place the parts are put together."""

import argparse
import dataclasses
import json
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TextIO

from text_moderation.moderation_pipeline import ModerationPipeline
from text_moderation.moderation_records import ModerationRecords
from text_moderation.moderation_types import (
    AuditEntry,
    Classifier,
    ClassifierNotSetUp,
    ConflictingItem,
    InvalidItem,
    InvalidPolicy,
    InvalidReview,
    PolicyMismatch,
    ReviewItem,
    ReviewNotPending,
    StoreBusy,
    TextItem,
    Verdict,
)
from text_moderation.openai_moderation_classifier import (
    OpenAIModerationClassifier,
    build_openai_client,
)
from text_moderation.sqlite_moderation_store import SqliteModerationStore
from text_moderation.threshold_policy import load_policy


class MissingSetting(Exception):
    """The environment lacks a variable the command needs."""


# What a command can refuse. Each is printed as an error, and the command returns 1.
_REFUSALS = (
    ClassifierNotSetUp,
    ConflictingItem,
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
        store = SqliteModerationStore(_setting(environ, "MODERATION_DATABASE"))
        try:
            result = _result_of(arguments, environ, stdin, store, classifier)
        finally:
            store.close()
    except _REFUSALS as refusal:
        _print_json({"error": type(refusal).__name__, "message": str(refusal)}, stdout)
        return 1
    _print_json(_as_objects(result), stdout)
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
    return parser


def _at_least_one(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("is below 1")
    return number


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
        key = environ.get("OPENAI_API_KEY", "")
        classifier = OpenAIModerationClassifier(
            policy.model, lambda: build_openai_client(key)
        )
    return ModerationPipeline(classifier, policy, store)


def _setting(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name)
    if not value:
        raise MissingSetting(f"`{name}` is not set")
    return value


def _as_objects(
    result: AuditEntry | list[AuditEntry] | list[ReviewItem],
) -> dict[str, object] | list[dict[str, object]]:
    if isinstance(result, list):
        return [dataclasses.asdict(one) for one in result]
    return dataclasses.asdict(result)


def _print_json(value: object, stdout: TextIO) -> None:
    # A time is printed as ISO 8601 text.
    json.dump(value, stdout, indent=2, default=datetime.isoformat)
    stdout.write("\n")


if __name__ == "__main__":
    sys.exit(main())
