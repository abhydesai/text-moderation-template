"""`submit`: rules 1, 3, 5, 6, 9, 10, 12, 14, 15, 20, 23, 28 and 29, for a submission."""

import math
import socket
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta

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
    ConflictingItem,
    InvalidItem,
    Policy,
    PolicyMismatch,
    Reason,
    Scores,
    TextItem,
    Verdict,
)
from text_moderation.sqlite_moderation_store import SqliteModerationStore

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
ITEM = TextItem("item-1", "some text", "author-1", "context-1")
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


class ErrorWithTwoArguments(ClassifierError):
    """A classifier's own error, which cannot be built from a reason alone."""

    def __init__(self, text: str, attempt: int) -> None:
        super().__init__(f"attempt {attempt} failed on: {text}")


class ClassifierThatReadsTheClock(ScriptedClassifier):
    """Keeps the time of its one call in `scored_at`."""

    def __init__(self, clock: TickingClock, *answers: Scores | Exception) -> None:
        super().__init__(*answers)
        self._clock = clock
        self.scored_at: datetime | None = None

    def score(self, text: str) -> Scores:
        self.scored_at = self._clock()
        return super().score(text)


@pytest.fixture
def store() -> Iterator[SqliteModerationStore]:
    store = SqliteModerationStore(":memory:")
    yield store
    store.close()


def pipeline_with(
    store: SqliteModerationStore, classifier: ScriptedClassifier, policy: Policy = POLICY
) -> ModerationPipeline:
    return ModerationPipeline(classifier, policy, store, now=lambda: NOW)


def entry_with(verdict: Verdict, basis: Basis, **fields: object) -> AuditEntry:
    """The entry a submission of `ITEM` writes: every field, as rule 23 lists them."""
    entry = AuditEntry(
        item_id="item-1",
        at=NOW,
        verdict=verdict,
        basis=basis,
        reasons=(),
        scores=None,
        classifier="scripted",
        model_asked="scripted-1",
        model_reported=None,
        policy_version="policy-1",
        failure=None,
        reviewer_id=None,
        note=None,
    )
    return replace(entry, **fields)


# The first entry of every item: the claim of its id, written before it is scored.
CLAIM = entry_with(Verdict.HOLD, Basis.CLAIM)


@pytest.mark.parametrize(
    ("scores", "verdict", "reasons"),
    [
        (scores_of(insult=0.49, spam=0.29, threat=1.0), Verdict.ALLOW, ()),
        (scores_of(insult=0.2, spam=0.3), Verdict.FLAG, (Reason("spam", 0.3, 0.3),)),
        (scores_of(insult=0.95, spam=0.4), Verdict.BLOCK, (Reason("insult", 0.95, 0.9),)),
    ],
    ids=["allow", "flag", "block"],
)
def test_valid_scores_give_the_policys_verdict_in_one_entry_with_every_score(
    store: SqliteModerationStore,
    scores: Scores,
    verdict: Verdict,
    reasons: tuple[Reason, ...],
) -> None:
    entry = pipeline_with(store, ScriptedClassifier(scores)).submit(ITEM)
    assert entry == entry_with(
        verdict,
        Basis.SCORES,
        reasons=reasons,
        scores=scores.by_category,
        model_reported="scripted-1-reported",
    )
    assert store.entries_for("item-1") == [CLAIM, entry]


def test_the_same_item_twice_returns_the_same_entry_and_is_scored_once(
    store: SqliteModerationStore,
) -> None:
    classifier = ScriptedClassifier(scores_of(insult=0.7))
    pipeline = pipeline_with(store, classifier)
    first = pipeline.submit(ITEM)
    assert pipeline.submit(ITEM) == first
    assert classifier.texts == ["some text"]
    assert store.entries_for("item-1") == [CLAIM, first]


@pytest.mark.parametrize(
    "different",
    [
        replace(ITEM, text="some  text"),
        replace(ITEM, author_id="author-2"),
        replace(ITEM, context_id="context-2"),
    ],
    ids=["another text", "another author", "another context"],
)
def test_a_known_id_with_different_content_is_a_conflict_and_is_not_scored(
    store: SqliteModerationStore, different: TextItem
) -> None:
    classifier = ScriptedClassifier(scores_of())
    pipeline = pipeline_with(store, classifier)
    first = pipeline.submit(ITEM)
    stored = store.find_item("item-1")
    with pytest.raises(ConflictingItem):
        pipeline.submit(different)
    assert classifier.texts == ["some text"]
    assert store.find_item("item-1") == stored
    assert store.entries_for("item-1") == [CLAIM, first]


def test_the_classifier_gets_the_normalised_text_and_the_store_the_text_as_written(
    store: SqliteModerationStore,
) -> None:
    written = "  some\u200b   te\u200bxt\n"
    classifier = ScriptedClassifier(scores_of())
    # The clock and the normaliser are the ones a pipeline has when none is passed in.
    entry = ModerationPipeline(classifier, POLICY, store).submit(
        replace(ITEM, text=written)
    )
    assert classifier.texts == ["some text"]
    stored = store.find_item("item-1")
    assert stored is not None
    assert stored.item.text == written
    assert entry.at.utcoffset() == timedelta(0)
    assert stored.received_at.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "answer", [scores_of(), ClassifierError("timeout")], ids=["scores", "a failure"]
)
def test_an_item_is_received_before_it_is_scored_and_its_entry_is_timed_after(
    store: SqliteModerationStore, answer: Scores | Exception
) -> None:
    clock = TickingClock(NOW)
    classifier = ClassifierThatReadsTheClock(clock, answer)
    entry = ModerationPipeline(classifier, POLICY, store, now=clock).submit(ITEM)
    stored = store.find_item("item-1")
    assert stored is not None
    assert classifier.scored_at is not None
    assert stored.received_at < classifier.scored_at < entry.at


def test_a_known_id_with_text_that_is_empty_after_normalising_is_a_conflict(
    store: SqliteModerationStore,
) -> None:
    classifier = ScriptedClassifier(scores_of())
    pipeline = pipeline_with(store, classifier)
    first = pipeline.submit(ITEM)
    with pytest.raises(ConflictingItem):
        pipeline.submit(replace(ITEM, text=" \u200b\n"))
    assert classifier.texts == ["some text"]
    assert store.entries_for("item-1") == [CLAIM, first]


@pytest.mark.parametrize(
    "invalid",
    [
        replace(ITEM, item_id=""),
        replace(ITEM, author_id=""),
        replace(ITEM, context_id=""),
        replace(ITEM, text=" \u200b\n"),
    ],
    ids=["no id", "no author", "no context", "no text after normalising"],
)
def test_an_invalid_item_is_refused_and_is_neither_stored_nor_scored(
    store: SqliteModerationStore, invalid: TextItem
) -> None:
    classifier = ScriptedClassifier()
    with pytest.raises(InvalidItem):
        pipeline_with(store, classifier).submit(invalid)
    assert classifier.texts == []
    assert store.find_item(invalid.item_id) is None
    assert store.entries_for(invalid.item_id) == []


@pytest.mark.parametrize(
    ("raised", "code"),
    [
        (ClassifierError("malformed_response"), "malformed_response"),
        (ClassifierError("http_400"), "http_400"),
        (ValueError("could not score: some text"), "unexpected_ValueError"),
        (ClassifierError("could not score: some text"), "unexpected_ClassifierError"),
        (ClassifierError("unexpected_text"), "unexpected_ClassifierError"),
        (ErrorWithTwoArguments("some text", 3), "unexpected_ErrorWithTwoArguments"),
    ],
    ids=[
        "a response that cannot be read",
        "a status that is not the provider's failure",
        "another exception",
        "a reason that is not a code",
        "a reason with the prefix of a code",
        "a subclass with its own arguments",
    ],
)
def test_a_classifier_failure_gives_hold_with_a_failure_code_and_no_message(
    store: SqliteModerationStore, raised: Exception, code: str
) -> None:
    entry = pipeline_with(store, ScriptedClassifier(raised)).submit(ITEM)
    assert entry == entry_with(Verdict.HOLD, Basis.CLASSIFIER_FAILURE, failure=code)
    assert store.entries_for("item-1") == [CLAIM, entry]


@pytest.mark.parametrize(
    ("scores", "code"),
    [
        (Scores({"insult": 0.1, "spam": 0.1}, "m"), "category_mismatch"),
        (
            Scores({"insult": 0.1, "spam": 0.1, "threat": 0.1, "x": 0.1}, "m"),
            "category_mismatch",
        ),
        (scores_of(insult=math.nan), "invalid_score"),
        (scores_of(insult=math.inf), "invalid_score"),
        (scores_of(insult=1.01), "invalid_score"),
        (scores_of(insult=-0.01), "invalid_score"),
        (scores_of(insult=10**400), "invalid_score"),
        (scores_of(insult=True), "invalid_score"),
    ],
    ids=[
        "a category missing",
        "a category the policy lacks",
        "not a number",
        "infinite",
        "above 1",
        "below 0",
        "a whole number too large for a float",
        "a boolean",
    ],
)
def test_scores_that_cannot_be_used_are_a_failure_with_their_code(
    store: SqliteModerationStore, scores: Scores, code: str
) -> None:
    entry = pipeline_with(store, ScriptedClassifier(scores)).submit(ITEM)
    assert entry == entry_with(Verdict.HOLD, Basis.CLASSIFIER_FAILURE, failure=code)


def test_with_no_retries_a_failure_at_submit_is_flagged_as_unscored_at_once(
    store: SqliteModerationStore,
) -> None:
    classifier = ScriptedClassifier(ClassifierError("malformed_response"))
    entry = pipeline_with(store, classifier, replace(POLICY, retries=0)).submit(ITEM)
    assert entry == entry_with(
        Verdict.FLAG, Basis.CLASSIFIER_FAILURE, failure="malformed_response"
    )
    assert store.entries_for("item-1") == [CLAIM, entry]


@pytest.mark.parametrize("code", ["timeout", "unreachable", "http_429", "http_503"])
def test_a_failure_of_the_provider_at_submit_gives_hold_with_no_retries_left_to_use(
    store: SqliteModerationStore, code: str
) -> None:
    classifier = ScriptedClassifier(ClassifierError(code))
    entry = pipeline_with(store, classifier, replace(POLICY, retries=0)).submit(ITEM)
    assert entry == entry_with(Verdict.HOLD, Basis.PROVIDER_FAILURE, failure=code)
    assert store.entries_for("item-1") == [CLAIM, entry]


@pytest.mark.parametrize("retries", [0, 2])
def test_a_classifier_that_is_not_set_up_gives_hold_whatever_the_retries(
    store: SqliteModerationStore, retries: int
) -> None:
    classifier = ScriptedClassifier(ClassifierNotSetUp("http_401"))
    pipeline = pipeline_with(store, classifier, replace(POLICY, retries=retries))
    entry = pipeline.submit(ITEM)
    assert entry == entry_with(
        Verdict.HOLD, Basis.CLASSIFIER_NOT_SET_UP, failure="http_401"
    )
    assert store.entries_for("item-1") == [CLAIM, entry]


@pytest.mark.parametrize(
    "policy",
    [
        replace(POLICY, classifier="another"),
        replace(POLICY, model="scripted-2"),
        replace(
            POLICY, thresholds={**POLICY.thresholds, "x": CategoryThresholds(0.5, None)}
        ),
        replace(POLICY, thresholds={"insult": CategoryThresholds(0.5, None)}),
    ],
    ids=["another classifier", "another model", "a category more", "categories fewer"],
)
def test_a_policy_written_for_another_classifier_is_refused_when_the_pipeline_is_built(
    store: SqliteModerationStore, policy: Policy
) -> None:
    with pytest.raises(PolicyMismatch):
        ModerationPipeline(ScriptedClassifier(), policy, store)


def test_a_test_that_opens_a_network_connection_fails() -> None:
    refused = "the tests open no network connection"
    with pytest.raises(pytest.fail.Exception, match=refused), socket.socket() as plain:
        plain.connect(("127.0.0.1", 9))
    with pytest.raises(pytest.fail.Exception, match=refused):
        socket.create_connection(("a-host-name.invalid", 443), timeout=1)
    with pytest.raises(pytest.fail.Exception, match=refused):
        socket.gethostbyname("a-host-name.invalid")
    with pytest.raises(pytest.fail.Exception, match=refused):
        socket.gethostbyaddr("127.0.0.1")
