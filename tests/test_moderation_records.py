"""`ModerationRecords`: rules 17, 18, and 1, 5, 14, 20, 23 and 24 for a review."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.scripted_classifier import ScriptedClassifier, scores_of
from tests.ticking_clock import TickingClock
from text_moderation.moderation_pipeline import ModerationPipeline
from text_moderation.moderation_records import ModerationRecords
from text_moderation.moderation_types import (
    AuditEntry,
    Basis,
    CategoryThresholds,
    ClassifierError,
    ClassifierNotSetUp,
    InvalidReview,
    Policy,
    Reason,
    ReviewItem,
    ReviewNotPending,
    Scores,
    TextItem,
    Verdict,
)
from text_moderation.sqlite_moderation_store import SqliteModerationStore

START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
REVIEWED_AT = datetime(2026, 1, 3, 12, 0, tzinfo=UTC)
# A failure of the item's own, which uses a retry.
MALFORMED = ClassifierError("malformed_response")
FLAGGED = scores_of(insult=0.7)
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


@pytest.fixture
def database_path(tmp_path: Path) -> str:
    return str(tmp_path / "moderation.db")


@pytest.fixture
def store(database_path: str) -> Iterator[SqliteModerationStore]:
    store = SqliteModerationStore(database_path)
    yield store
    store.close()


def item(number: int, text: str = "some text") -> TextItem:
    return TextItem(f"item-{number}", text, "author-1", "context-1")


def pipeline_with(
    store: SqliteModerationStore, *answers: Scores | Exception, policy: Policy = POLICY
) -> ModerationPipeline:
    """A pipeline whose clock starts at `START` and ticks a minute per reading."""
    classifier = ScriptedClassifier(*answers)
    return ModerationPipeline(classifier, policy, store, now=TickingClock(START))


def submit_each(store: SqliteModerationStore, *answers: Scores | Exception) -> None:
    """Submit item-1, item-2 and so on, a minute apart, one per answer."""
    pipeline = pipeline_with(store, *answers)
    for number in range(1, len(answers) + 1):
        pipeline.submit(item(number))


def records_of(
    store: SqliteModerationStore, now: Callable[[], datetime] = lambda: REVIEWED_AT
) -> ModerationRecords:
    return ModerationRecords(store, now=now)


def test_the_queue_holds_the_oldest_flagged_items_up_to_the_limit_and_no_others(
    store: SqliteModerationStore,
) -> None:
    submit_each(
        store, FLAGGED, scores_of(), scores_of(insult=0.95), MALFORMED, FLAGGED, FLAGGED
    )
    records = records_of(store)
    records.review("item-1", "reviewer-1", Verdict.ALLOW)
    assert [pending.item_id for pending in records.pending_reviews(limit=10)] == [
        "item-5",
        "item-6",
    ]
    assert [pending.item_id for pending in records.pending_reviews(limit=1)] == ["item-5"]


def test_a_review_item_holds_the_text_as_written_and_its_flags_fields(
    store: SqliteModerationStore,
) -> None:
    written = "  some\u200b   text\n"
    pipeline = pipeline_with(store, scores_of(insult=0.7, spam=0.3))
    pipeline.submit(item(1, text=written))
    assert records_of(store).pending_reviews(limit=10) == [
        ReviewItem(
            item_id="item-1",
            author_id="author-1",
            context_id="context-1",
            text=written,
            received_at=START,
            flagged_at=START + timedelta(minutes=1),
            scores={"insult": 0.7, "spam": 0.3, "threat": 0.0},
            reasons=(Reason("insult", 0.7, 0.5), Reason("spam", 0.3, 0.3)),
            classifier="scripted",
            model_asked="scripted-1",
            policy_version="policy-1",
            failure=None,
            attempts=1,
        )
    ]


def test_an_item_that_failed_through_its_retries_is_in_the_queue_with_no_scores(
    store: SqliteModerationStore,
) -> None:
    # A refused key and a failure of the provider are entries but not attempts.
    not_attempts = (ClassifierNotSetUp("http_401"), ClassifierError("http_503"))
    failures = (*not_attempts, MALFORMED, MALFORMED)
    pipeline = pipeline_with(store, *failures, ClassifierError("http_400"))
    pipeline.submit(item(1))
    for _ in range(4):
        pipeline.retry_held(limit=10)
    (unscored,) = records_of(store).pending_reviews(limit=10)
    assert len(store.entries_for("item-1")) == 6
    assert unscored.attempts == 3
    assert unscored.scores is None
    assert unscored.reasons == ()
    assert unscored.failure == "http_400"
    assert unscored.flagged_at == store.entries_for("item-1")[-1].at


@pytest.mark.parametrize("verdict", [Verdict.ALLOW, Verdict.BLOCK])
def test_a_review_appends_one_entry_with_the_fields_of_a_review(
    store: SqliteModerationStore, verdict: Verdict
) -> None:
    # The review copies the policy version of the flag it resolves.
    earlier_policy = replace(POLICY, version="policy-0")
    pipeline_with(store, FLAGGED, policy=earlier_policy).submit(item(1))
    note = "  quotes some text, kept as written\n"
    entry = records_of(store).review("item-1", "reviewer-1", verdict, note)
    assert entry == AuditEntry(
        item_id="item-1",
        at=REVIEWED_AT,
        verdict=verdict,
        basis=Basis.REVIEW,
        reasons=(),
        scores=None,
        classifier=None,
        model_asked=None,
        model_reported=None,
        policy_version="policy-0",
        failure=None,
        reviewer_id="reviewer-1",
        note=note,
    )
    history = records_of(store).history("item-1")
    assert len(history) == 3
    assert history[2] == entry
    assert records_of(store).pending_reviews(limit=10) == []


def test_a_review_copies_the_policy_version_of_the_flag_not_of_the_first_entry(
    store: SqliteModerationStore,
) -> None:
    pipeline_with(store, MALFORMED, policy=replace(POLICY, version="policy-0")).submit(
        item(1)
    )
    pipeline_with(store, FLAGGED).retry_held(limit=10)
    review = records_of(store).review("item-1", "reviewer-1", Verdict.ALLOW)
    assert review.policy_version == "policy-1"
    assert store.entries_for("item-1")[-1] == review


def test_a_review_with_no_note_stores_none(store: SqliteModerationStore) -> None:
    submit_each(store, FLAGGED)
    review = records_of(store).review("item-1", "reviewer-1", Verdict.BLOCK)
    assert review.note is None
    assert records_of(store).history("item-1")[-1] == review


def test_after_a_review_the_same_item_again_returns_the_reviews_entry_unscored(
    store: SqliteModerationStore,
) -> None:
    classifier = ScriptedClassifier(FLAGGED)
    pipeline = ModerationPipeline(classifier, POLICY, store, now=lambda: START)
    flag = pipeline.submit(item(1))
    # The review has the time of the flag: the order is the store's, not the times'.
    review = records_of(store, now=lambda: START).review(
        "item-1", "reviewer-1", Verdict.ALLOW
    )
    assert pipeline.submit(item(1)) == review
    assert records_of(store).history("item-1")[1:] == [flag, review]
    assert len(classifier.texts) == 1


@pytest.mark.parametrize(
    ("reviewer_id", "verdict"),
    [("reviewer-1", Verdict.FLAG), ("reviewer-1", Verdict.HOLD), ("", Verdict.ALLOW)],
    ids=["flag", "hold", "no reviewer"],
)
def test_an_invalid_review_is_refused_and_appends_nothing(
    store: SqliteModerationStore, reviewer_id: str, verdict: Verdict
) -> None:
    submit_each(store, FLAGGED)
    with pytest.raises(InvalidReview):
        records_of(store).review("item-1", reviewer_id, verdict)
    assert len(store.entries_for("item-1")) == 2


def test_a_review_of_an_item_that_is_not_flagged_is_refused_and_appends_nothing(
    store: SqliteModerationStore,
) -> None:
    submit_each(store, scores_of(), scores_of(insult=0.95), MALFORMED)
    records = records_of(store)
    for item_id in ("item-1", "item-2", "item-3", "item-unknown"):
        with pytest.raises(ReviewNotPending):
            records.review(item_id, "reviewer-1", Verdict.ALLOW)
    assert [len(store.entries_for(f"item-{n}")) for n in (1, 2, 3)] == [2, 2, 2]
    assert store.entries_for("item-unknown") == []


def test_a_second_review_of_an_item_is_refused(store: SqliteModerationStore) -> None:
    submit_each(store, FLAGGED)
    records = records_of(store)
    first = records.review("item-1", "reviewer-1", Verdict.BLOCK)
    with pytest.raises(ReviewNotPending):
        records.review("item-1", "reviewer-2", Verdict.ALLOW)
    assert records.history("item-1")[2:] == [first]


class ClockThatLetsAnotherReviewGoFirst:
    """Before it gives the time, another reviewer finishes a review of the item."""

    def __init__(self, other: ModerationRecords) -> None:
        self._other = other
        self.entry_of_the_other: AuditEntry | None = None

    def __call__(self) -> datetime:
        self.entry_of_the_other = self._other.review(
            "item-1", "reviewer-2", Verdict.BLOCK
        )
        return REVIEWED_AT


def test_of_two_reviews_of_one_item_at_the_same_moment_one_succeeds(
    store: SqliteModerationStore, database_path: str
) -> None:
    submit_each(store, FLAGGED)
    other_store = SqliteModerationStore(database_path)
    clock = ClockThatLetsAnotherReviewGoFirst(records_of(other_store))
    with pytest.raises(ReviewNotPending):
        records_of(store, now=clock).review("item-1", "reviewer-1", Verdict.ALLOW)
    other_store.close()
    assert clock.entry_of_the_other is not None
    assert store.entries_for("item-1")[2:] == [clock.entry_of_the_other]


@pytest.mark.parametrize("limit", [0, -1])
def test_a_queue_limit_below_one_is_refused(
    store: SqliteModerationStore, limit: int
) -> None:
    with pytest.raises(ValueError, match="limit"):
        records_of(store).pending_reviews(limit=limit)


def test_an_unknown_item_has_an_empty_history(store: SqliteModerationStore) -> None:
    assert records_of(store).history("item-unknown") == []
