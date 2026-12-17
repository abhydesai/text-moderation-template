"""`retry_held`: rules 13 to 16 and 29, and rules 20 and 23 for a retry."""

import traceback
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.scripted_classifier import ScriptedClassifier, scores_of
from tests.ticking_clock import TickingClock
from text_moderation.moderation_pipeline import ModerationPipeline
from text_moderation.moderation_types import (
    AuditEntry,
    Basis,
    CategoryThresholds,
    ClassifierError,
    ClassifierNotSetUp,
    Policy,
    Reason,
    Scores,
    TextItem,
    Verdict,
)
from text_moderation.sqlite_moderation_store import SqliteModerationStore

START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
RETRIED_AT = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
# A failure of the item's own, which uses a retry.
MALFORMED = ClassifierError("malformed_response")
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


def submit_each(store: SqliteModerationStore, *answers: Scores | Exception) -> None:
    """Submit item-1, item-2 and so on, a minute apart, one per answer."""
    pipeline = ModerationPipeline(
        ScriptedClassifier(*answers), POLICY, store, now=TickingClock(START)
    )
    for number in range(1, len(answers) + 1):
        pipeline.submit(item(number))


def retrying(
    store: SqliteModerationStore, classifier: ScriptedClassifier, policy: Policy = POLICY
) -> ModerationPipeline:
    return ModerationPipeline(classifier, policy, store, now=lambda: RETRIED_AT)


def verdicts_and_bases(
    store: SqliteModerationStore, item_id: str
) -> list[tuple[Verdict, Basis]]:
    """The verdict and the basis of each entry after the item's claim."""
    claim, *later = store.entries_for(item_id)
    assert (claim.verdict, claim.basis) == (Verdict.HOLD, Basis.CLAIM)
    return [(entry.verdict, entry.basis) for entry in later]


HOLD_AFTER_A_FAILURE = (Verdict.HOLD, Basis.CLASSIFIER_FAILURE)
FLAG_AFTER_A_FAILURE = (Verdict.FLAG, Basis.CLASSIFIER_FAILURE)
HOLD_NOT_SET_UP = (Verdict.HOLD, Basis.CLASSIFIER_NOT_SET_UP)
HOLD_ON_THE_PROVIDER = (Verdict.HOLD, Basis.PROVIDER_FAILURE)


def test_only_the_oldest_held_items_up_to_the_limit_are_scored_again(
    store: SqliteModerationStore,
) -> None:
    submit_each(
        store, scores_of(), MALFORMED, scores_of(insult=0.7), MALFORMED, MALFORMED
    )
    classifier = ScriptedClassifier(scores_of(), scores_of(insult=0.95))
    appended = retrying(store, classifier).retry_held(limit=2)
    assert [(entry.item_id, entry.verdict) for entry in appended] == [
        ("item-2", Verdict.ALLOW),
        ("item-4", Verdict.BLOCK),
    ]
    assert [len(store.entries_for(f"item-{n}")) for n in range(1, 6)] == [2, 3, 2, 3, 2]
    held = store.list_by_verdict(Verdict.HOLD, limit=10)
    assert [stored.item.item_id for stored in held] == ["item-5"]


def test_a_retry_that_succeeds_appends_one_entry_under_the_active_policy(
    store: SqliteModerationStore,
) -> None:
    pipeline = ModerationPipeline(ScriptedClassifier(MALFORMED), POLICY, store)
    pipeline.submit(item(1, text="  some\u200b   text\n"))
    classifier = ScriptedClassifier(scores_of(insult=0.2, spam=0.3))
    # Under `POLICY` these scores give flag. The active policy blocks spam at 0.3.
    blocking_spam = {**POLICY.thresholds, "spam": CategoryThresholds(0.1, 0.3)}
    active = replace(POLICY, version="policy-2", thresholds=blocking_spam)
    appended = retrying(store, classifier, active).retry_held(limit=10)
    assert appended == [
        AuditEntry(
            item_id="item-1",
            at=RETRIED_AT,
            verdict=Verdict.BLOCK,
            basis=Basis.SCORES,
            reasons=(Reason("spam", 0.3, 0.3),),
            scores={"insult": 0.2, "spam": 0.3, "threat": 0.0},
            classifier="scripted",
            model_asked="scripted-1",
            model_reported="scripted-1-reported",
            policy_version="policy-2",
            failure=None,
            reviewer_id=None,
            note=None,
        )
    ]
    assert classifier.texts == ["some text"]
    stored = store.find_item("item-1")
    assert stored is not None
    assert stored.latest == appended[0]
    assert store.entries_for("item-1")[2:] == appended


def test_with_two_retries_three_failures_give_hold_hold_and_an_unscored_flag(
    store: SqliteModerationStore,
) -> None:
    submit_each(store, MALFORMED)
    classifier = ScriptedClassifier(ClassifierError("http_400"), MALFORMED)
    pipeline = retrying(store, classifier)
    first_retry = pipeline.retry_held(limit=10)
    second_retry = pipeline.retry_held(limit=10)
    assert verdicts_and_bases(store, "item-1") == [
        HOLD_AFTER_A_FAILURE,
        HOLD_AFTER_A_FAILURE,
        FLAG_AFTER_A_FAILURE,
    ]
    assert store.entries_for("item-1")[2:] == first_retry + second_retry
    assert first_retry[0].failure == "http_400"
    unscored = second_retry[0]
    assert unscored == AuditEntry(
        item_id="item-1",
        at=RETRIED_AT,
        verdict=Verdict.FLAG,
        basis=Basis.CLASSIFIER_FAILURE,
        reasons=(),
        scores=None,
        classifier="scripted",
        model_asked="scripted-1",
        model_reported=None,
        policy_version="policy-1",
        failure="malformed_response",
        reviewer_id=None,
        note=None,
    )
    assert pipeline.retry_held(limit=10) == []
    assert len(classifier.texts) == 2


def test_a_classifier_that_is_not_set_up_ends_the_run_and_appends_nothing(
    store: SqliteModerationStore,
) -> None:
    submit_each(store, MALFORMED, MALFORMED, MALFORMED)
    classifier = ScriptedClassifier(scores_of(), ClassifierNotSetUp("http_401"))
    with pytest.raises(ClassifierNotSetUp, match="http_401"):
        retrying(store, classifier).retry_held(limit=10)
    assert len(classifier.texts) == 2
    assert [len(store.entries_for(f"item-{n}")) for n in (1, 2, 3)] == [3, 2, 2]
    held = store.list_by_verdict(Verdict.HOLD, limit=10)
    assert [stored.item.item_id for stored in held] == ["item-2", "item-3"]


def test_the_error_that_ends_a_run_shows_no_message_from_the_classifier(
    store: SqliteModerationStore,
) -> None:
    submit_each(store, MALFORMED)
    classifier = ScriptedClassifier(ClassifierNotSetUp("refused for: some text"))
    with pytest.raises(ClassifierNotSetUp) as raised:
        retrying(store, classifier).retry_held(limit=10)
    assert raised.value.reason == "unexpected_ClassifierNotSetUp"
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    assert "some text" not in "".join(traceback.format_exception(raised.value))


def test_a_classifier_that_is_not_set_up_uses_none_of_an_items_retries(
    store: SqliteModerationStore,
) -> None:
    submit_each(store, ClassifierNotSetUp("http_401"))
    classifier = ScriptedClassifier(ClassifierNotSetUp("http_403"), *[MALFORMED] * 3)
    pipeline = retrying(store, classifier)
    with pytest.raises(ClassifierNotSetUp):
        pipeline.retry_held(limit=10)
    for _ in range(3):
        pipeline.retry_held(limit=10)
    assert verdicts_and_bases(store, "item-1") == [
        HOLD_NOT_SET_UP,
        HOLD_AFTER_A_FAILURE,
        HOLD_AFTER_A_FAILURE,
        FLAG_AFTER_A_FAILURE,
    ]


@pytest.mark.parametrize("code", ["timeout", "unreachable", "http_429", "http_503"])
def test_an_item_stays_held_through_more_failures_of_the_provider_than_it_has_retries(
    store: SqliteModerationStore, code: str
) -> None:
    provider_failure = ClassifierError(code)
    submit_each(store, provider_failure)
    pipeline = retrying(store, ScriptedClassifier(*[provider_failure] * 4))
    for _ in range(4):
        (appended,) = pipeline.retry_held(limit=10)
        assert appended.failure == code
    assert verdicts_and_bases(store, "item-1") == [HOLD_ON_THE_PROVIDER] * 5


def test_a_run_goes_on_to_the_next_item_after_a_failure_of_the_provider(
    store: SqliteModerationStore,
) -> None:
    submit_each(store, MALFORMED, MALFORMED)
    classifier = ScriptedClassifier(ClassifierError("http_503"), scores_of())
    appended = retrying(store, classifier).retry_held(limit=10)
    assert [(entry.item_id, entry.verdict, entry.basis) for entry in appended] == [
        ("item-1", *HOLD_ON_THE_PROVIDER),
        ("item-2", Verdict.ALLOW, Basis.SCORES),
    ]


def test_failures_of_the_provider_between_an_items_own_failures_use_no_retry(
    store: SqliteModerationStore,
) -> None:
    submit_each(store, MALFORMED)
    answers = (ClassifierError("timeout"), MALFORMED, ClassifierError("http_500"))
    pipeline = retrying(store, ScriptedClassifier(*answers, MALFORMED))
    for _ in range(4):
        pipeline.retry_held(limit=10)
    assert verdicts_and_bases(store, "item-1") == [
        HOLD_AFTER_A_FAILURE,
        HOLD_ON_THE_PROVIDER,
        HOLD_AFTER_A_FAILURE,
        HOLD_ON_THE_PROVIDER,
        FLAG_AFTER_A_FAILURE,
    ]


class ClassifierThatLetsAnotherRunGoFirst(ScriptedClassifier):
    """Before it answers, another pipeline finishes its own `retry_held`."""

    def __init__(self, other: ModerationPipeline, *answers: Scores | Exception) -> None:
        super().__init__(*answers)
        self._other = other
        self.appended_by_the_other: list[AuditEntry] = []

    def score(self, text: str) -> Scores:
        self.appended_by_the_other = self._other.retry_held(limit=10)
        return super().score(text)


def test_two_runs_at_the_same_moment_that_both_fail_append_one_entry_for_an_item(
    store: SqliteModerationStore, database_path: str
) -> None:
    submit_each(store, MALFORMED)
    other_store = SqliteModerationStore(database_path)
    other = retrying(other_store, ScriptedClassifier(MALFORMED))
    classifier = ClassifierThatLetsAnotherRunGoFirst(other, MALFORMED)
    appended = retrying(store, classifier).retry_held(limit=10)
    other_store.close()
    assert appended == []
    assert store.entries_for("item-1")[2:] == classifier.appended_by_the_other
    assert verdicts_and_bases(store, "item-1") == [HOLD_AFTER_A_FAILURE] * 2


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_below_one_is_refused(store: SqliteModerationStore, limit: int) -> None:
    submit_each(store, MALFORMED)
    classifier = ScriptedClassifier()
    with pytest.raises(ValueError, match="limit"):
        retrying(store, classifier).retry_held(limit=limit)
    assert classifier.texts == []
