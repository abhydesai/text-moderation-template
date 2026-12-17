"""`submit` claims an id and calls the classifier with no lock held: rules 30 to 32."""

import sqlite3
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.scripted_classifier import ScriptedClassifier, scores_of
from text_moderation.moderation_pipeline import ModerationPipeline
from text_moderation.moderation_records import ModerationRecords
from text_moderation.moderation_types import (
    AuditEntry,
    Basis,
    CategoryThresholds,
    Policy,
    Scores,
    StoreBusy,
    TextItem,
    Verdict,
)
from text_moderation.sqlite_moderation_store import SqliteModerationStore

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
ITEM = TextItem("item-1", "some text", "author-1", "context-1")
FLAGGED_EARLIER = TextItem("item-2", "other text", "author-1", "context-1")
POLICY = Policy(
    version="policy-1",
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
HOLD_AS_CLAIMED = (Verdict.HOLD, Basis.CLAIM)
# Long enough that only a test that has already failed waits for it.
FAILED_TEST_WAIT_SECONDS = 30


@pytest.fixture
def database_path(tmp_path: Path) -> str:
    return str(tmp_path / "moderation.db")


@pytest.fixture
def store(database_path: str) -> Iterator[SqliteModerationStore]:
    store = SqliteModerationStore(database_path)
    yield store
    store.close()


def pipeline_with(
    store: SqliteModerationStore, classifier: ScriptedClassifier
) -> ModerationPipeline:
    return ModerationPipeline(classifier, POLICY, store, now=lambda: NOW)


class ClassifierThatWaits(ScriptedClassifier):
    """Says when its call has started, and answers only once it is released."""

    def __init__(self, *answers: Scores | Exception) -> None:
        super().__init__(*answers)
        self.called = threading.Event()
        self.released = threading.Event()

    def score(self, text: str) -> Scores:
        self.called.set()
        assert self.released.wait(timeout=FAILED_TEST_WAIT_SECONDS)
        return super().score(text)


def test_while_a_classifier_call_runs_a_second_submission_a_review_and_a_read_return(
    store: SqliteModerationStore, database_path: str
) -> None:
    pipeline_with(store, ScriptedClassifier(scores_of(insult=0.7))).submit(
        FLAGGED_EARLIER
    )
    waiting = ClassifierThatWaits(scores_of(insult=0.95))
    first_submission: list[AuditEntry] = []

    def submit_from_another_thread() -> None:
        # A store object is used only by the thread that made it.
        own_store = SqliteModerationStore(database_path)
        try:
            first_submission.append(pipeline_with(own_store, waiting).submit(ITEM))
        finally:
            own_store.close()

    thread = threading.Thread(target=submit_from_another_thread)
    thread.start()
    assert waiting.called.wait(timeout=FAILED_TEST_WAIT_SECONDS)
    try:
        unused = ScriptedClassifier()
        second = pipeline_with(store, unused).submit(ITEM)
        review = ModerationRecords(store).review("item-2", "reviewer-1", Verdict.ALLOW)
        read_meanwhile = store.entries_for("item-1")
    finally:
        waiting.released.set()
        thread.join(timeout=FAILED_TEST_WAIT_SECONDS)

    assert (second.verdict, second.basis) == HOLD_AS_CLAIMED
    assert unused.texts == []
    assert review.verdict is Verdict.ALLOW
    assert read_meanwhile == [second]
    (blocked,) = first_submission
    assert (blocked.verdict, blocked.basis) == (Verdict.BLOCK, Basis.SCORES)
    assert store.entries_for("item-1") == [second, blocked]
    assert waiting.texts == ["some text"]


class ProcessEnded(BaseException):
    """Stands for the end of the process in the middle of a classifier call."""


class ClassifierWhoseProcessEnds(ScriptedClassifier):
    def score(self, text: str) -> Scores:
        raise ProcessEnded


def test_a_claim_left_with_no_verdict_stays_held_and_retry_held_scores_it(
    store: SqliteModerationStore,
) -> None:
    with pytest.raises(ProcessEnded):
        pipeline_with(store, ClassifierWhoseProcessEnds()).submit(ITEM)
    (claim,) = store.entries_for("item-1")
    assert (claim.verdict, claim.basis) == HOLD_AS_CLAIMED
    assert (claim.scores, claim.failure) == (None, None)

    retrying = pipeline_with(store, ScriptedClassifier(scores_of(insult=0.7)))
    (flag,) = retrying.retry_held(limit=10)

    assert (flag.verdict, flag.basis) == (Verdict.FLAG, Basis.SCORES)
    assert store.entries_for("item-1") == [claim, flag]


class ClassifierThatLeavesTheStoreBusy(ScriptedClassifier):
    """Before it answers, another connection takes the store's write lock."""

    def __init__(self, database_path: str, *answers: Scores | Exception) -> None:
        super().__init__(*answers)
        self.writer = sqlite3.connect(database_path, isolation_level=None)

    def score(self, text: str) -> Scores:
        self.writer.execute("BEGIN IMMEDIATE")
        return super().score(text)


def test_a_claim_whose_verdict_meets_a_busy_store_stays_held_for_retry_held(
    database_path: str,
) -> None:
    store = SqliteModerationStore(database_path, wait_seconds=0.05)
    classifier = ClassifierThatLeavesTheStoreBusy(database_path, scores_of(insult=0.95))
    with pytest.raises(StoreBusy):
        pipeline_with(store, classifier).submit(ITEM)
    classifier.writer.execute("ROLLBACK")
    classifier.writer.close()
    (claim,) = store.entries_for("item-1")
    assert (claim.verdict, claim.basis) == HOLD_AS_CLAIMED

    retrying = pipeline_with(store, ScriptedClassifier(scores_of(insult=0.7)))
    (flag,) = retrying.retry_held(limit=10)
    store.close()

    assert (flag.verdict, flag.basis) == (Verdict.FLAG, Basis.SCORES)


class ClassifierThatLetsARetryRunGoFirst(ScriptedClassifier):
    """Before it answers, another pipeline finishes a `retry_held` run."""

    def __init__(self, other: ModerationPipeline, *answers: Scores | Exception) -> None:
        super().__init__(*answers)
        self._other = other

    def score(self, text: str) -> Scores:
        self._other.retry_held(limit=10)
        return super().score(text)


def test_a_submission_whose_claim_a_retry_run_scored_first_returns_that_runs_entry(
    store: SqliteModerationStore, database_path: str
) -> None:
    other_store = SqliteModerationStore(database_path)
    retry_run = pipeline_with(other_store, ScriptedClassifier(scores_of(insult=0.7)))
    classifier = ClassifierThatLetsARetryRunGoFirst(retry_run, scores_of(insult=0.95))

    entry = pipeline_with(store, classifier).submit(ITEM)
    other_store.close()

    assert (entry.verdict, entry.basis) == (Verdict.FLAG, Basis.SCORES)
    claim, appended = store.entries_for("item-1")
    assert (claim.verdict, claim.basis) == HOLD_AS_CLAIMED
    assert appended == entry
