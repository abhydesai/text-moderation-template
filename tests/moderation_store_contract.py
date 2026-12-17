"""The tests any `ModerationStore` must pass: rules 2 and 22, and the two orders.

To run them against another store, subclass `ModerationStoreContract` in a test file,
name the subclass `Test...`, and override the `open_store` fixture.
"""

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest

from text_moderation.moderation_types import (
    AuditEntry,
    Basis,
    ConflictingItem,
    ModerationStore,
    Reason,
    StoredItem,
    TextItem,
    Verdict,
)

OpenStore = Callable[..., ModerationStore]

START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
ITEM = TextItem("item-1", "some text", "author-1", "context-1")


def minutes_after_start(minutes: int) -> datetime:
    return START + timedelta(minutes=minutes)


def scored_entry(item_id: str, verdict: Verdict, at: datetime = START) -> AuditEntry:
    return AuditEntry(
        item_id=item_id,
        at=at,
        verdict=verdict,
        basis=Basis.SCORES,
        reasons=(Reason("insult", 0.7, 0.5), Reason("spam", 0.31, 0.3)),
        scores={"insult": 0.7, "spam": 0.31, "threat": 0.001},
        classifier="scripted",
        model_asked="scripted-1",
        model_reported="scripted-1-reported",
        policy_version="1",
        failure=None,
        reviewer_id=None,
        note=None,
    )


def failure_entry(item_id: str, verdict: Verdict, at: datetime = START) -> AuditEntry:
    return AuditEntry(
        item_id=item_id,
        at=at,
        verdict=verdict,
        basis=Basis.CLASSIFIER_FAILURE,
        reasons=(),
        scores=None,
        classifier="scripted",
        model_asked="scripted-1",
        model_reported=None,
        policy_version="1",
        failure="malformed_response",
        reviewer_id=None,
        note=None,
    )


def review_entry(item_id: str, verdict: Verdict, at: datetime) -> AuditEntry:
    return AuditEntry(
        item_id=item_id,
        at=at,
        verdict=verdict,
        basis=Basis.REVIEW,
        reasons=(),
        scores=None,
        classifier=None,
        model_asked=None,
        model_reported=None,
        policy_version="1",
        failure=None,
        reviewer_id="reviewer-1",
        note="a note, as written",
    )


def submit(
    store: ModerationStore,
    item: TextItem,
    verdict: Verdict,
    received_at: datetime = START,
) -> StoredItem:
    # Only a classifier failure gives hold, so a held item gets a failure's entry.
    build_entry = failure_entry if verdict is Verdict.HOLD else scored_entry
    entry = build_entry(item.item_id, verdict, at=received_at)
    stored, is_new = store.submit_once(item, received_at, entry)
    assert is_new
    return stored


class ModerationStoreContract:
    """The tests of the contract. A subclass gives the store through `open_store`."""

    @pytest.fixture
    def open_store(self) -> OpenStore:
        """A function that opens a new store object on the same data on each call.

        It takes `wait_seconds`, how long a writer waits for the write lock.
        """
        raise NotImplementedError

    @pytest.fixture
    def close_store(self) -> Callable[[ModerationStore], None]:
        """A function that closes a store object. A store with nothing to close keeps
        this one. The test with two threads calls it in the thread that opened the store.
        """
        return lambda store: None

    def test_a_new_item_is_stored_with_its_first_entry(
        self, open_store: OpenStore
    ) -> None:
        store = open_store()
        first_entry = scored_entry("item-1", Verdict.FLAG)
        stored, is_new = store.submit_once(ITEM, START, first_entry)
        assert stored == StoredItem(ITEM, START, first_entry, entry_count=1)
        assert is_new is True
        assert store.find_item("item-1") == stored
        assert store.entries_for("item-1") == [first_entry]

    def test_an_unknown_id_has_no_item_and_no_entries(
        self, open_store: OpenStore
    ) -> None:
        store = open_store()
        assert store.find_item("item-1") is None
        assert store.entries_for("item-1") == []

    def test_a_known_item_is_returned_as_not_new_and_nothing_changes(
        self, open_store: OpenStore
    ) -> None:
        store = open_store()
        stored = submit(store, ITEM, Verdict.FLAG)
        another_entry = scored_entry("item-1", Verdict.ALLOW)
        again = store.submit_once(ITEM, minutes_after_start(5), another_entry)
        assert again == (stored, False)
        assert store.find_item("item-1") == stored
        assert store.entries_for("item-1") == [stored.latest]

    @pytest.mark.parametrize(
        "different",
        [
            TextItem("item-1", "Some text", "author-1", "context-1"),
            TextItem("item-1", "some text", "author-2", "context-1"),
            TextItem("item-1", "some text", "author-1", "context-2"),
        ],
        ids=["another text", "another author", "another context"],
    )
    def test_a_known_id_with_different_content_is_a_conflict_and_nothing_changes(
        self, open_store: OpenStore, different: TextItem
    ) -> None:
        store = open_store()
        stored = submit(store, ITEM, Verdict.FLAG)
        with pytest.raises(ConflictingItem):
            store.submit_once(different, START, scored_entry("item-1", Verdict.ALLOW))
        assert store.find_item("item-1") == stored
        assert store.entries_for("item-1") == [stored.latest]

    def test_an_entry_is_appended_when_the_count_is_the_expected_one(
        self, open_store: OpenStore
    ) -> None:
        store = open_store()
        first = submit(store, ITEM, Verdict.FLAG).latest
        review = review_entry("item-1", Verdict.BLOCK, minutes_after_start(1))
        assert store.append_entry(review, expected_entries=1) is True
        assert store.find_item("item-1") == StoredItem(ITEM, START, review, entry_count=2)
        assert store.entries_for("item-1") == [first, review]

    @pytest.mark.parametrize("expected_entries", [0, 2])
    def test_an_append_with_the_wrong_count_is_refused_and_changes_nothing(
        self, open_store: OpenStore, expected_entries: int
    ) -> None:
        store = open_store()
        stored = submit(store, ITEM, Verdict.FLAG)
        review = review_entry("item-1", Verdict.BLOCK, minutes_after_start(1))
        assert store.append_entry(review, expected_entries) is False
        assert store.find_item("item-1") == stored
        assert store.entries_for("item-1") == [stored.latest]

    def test_an_append_to_an_unknown_item_is_refused(self, open_store: OpenStore) -> None:
        store = open_store()
        entry = scored_entry("item-1", Verdict.ALLOW)
        assert store.append_entry(entry, expected_entries=0) is False
        assert store.find_item("item-1") is None
        assert store.entries_for("item-1") == []

    def test_entries_keep_the_order_they_were_appended_in_whatever_their_times(
        self, open_store: OpenStore
    ) -> None:
        store = open_store()
        first = submit(store, ITEM, Verdict.HOLD, received_at=START).latest
        earlier = failure_entry("item-1", Verdict.HOLD, at=minutes_after_start(-10))
        same_time = scored_entry("item-1", Verdict.FLAG, at=minutes_after_start(-10))
        assert store.append_entry(earlier, expected_entries=1)
        assert store.append_entry(same_time, expected_entries=2)
        assert store.entries_for("item-1") == [first, earlier, same_time]
        stored = store.find_item("item-1")
        assert stored is not None
        assert stored.latest == same_time
        assert stored.entry_count == 3

    def test_entries_for_returns_only_that_items_entries(
        self, open_store: OpenStore
    ) -> None:
        store = open_store()
        first = submit(store, ITEM, Verdict.FLAG).latest
        other = TextItem("item-2", "other text", "author-1", "context-1")
        submit(store, other, Verdict.FLAG)
        assert store.entries_for("item-1") == [first]

    def test_list_by_verdict_returns_the_oldest_items_by_received_time_then_id(
        self, open_store: OpenStore
    ) -> None:
        store = open_store()
        # 13:30 at +02:00 is 11:30 UTC, the oldest, though its text sorts last.
        ahead_of_utc = datetime(2026, 1, 1, 13, 30, tzinfo=timezone(timedelta(hours=2)))
        received = {
            "item-d": minutes_after_start(3),
            "item-c": minutes_after_start(1),
            "item-b": minutes_after_start(1),
            "item-a": ahead_of_utc,
        }
        for item_id, received_at in received.items():
            item = TextItem(item_id, "some text", "author-1", "context-1")
            submit(store, item, Verdict.HOLD, received_at)
        held = store.list_by_verdict(Verdict.HOLD, limit=3)
        assert [stored.item.item_id for stored in held] == ["item-a", "item-b", "item-c"]
        assert held[0].received_at == ahead_of_utc
        assert len(store.list_by_verdict(Verdict.HOLD, limit=10)) == 4

    def test_list_by_verdict_goes_by_the_latest_verdict_only(
        self, open_store: OpenStore
    ) -> None:
        store = open_store()
        submit(store, ITEM, Verdict.HOLD)
        still_held = TextItem("item-2", "other text", "author-1", "context-1")
        submit(store, still_held, Verdict.HOLD, minutes_after_start(1))
        flag = scored_entry("item-1", Verdict.FLAG, at=minutes_after_start(2))
        assert store.append_entry(flag, expected_entries=1)
        held = store.list_by_verdict(Verdict.HOLD, limit=10)
        flagged = store.list_by_verdict(Verdict.FLAG, limit=10)
        assert [stored.item.item_id for stored in held] == ["item-2"]
        assert flagged == [StoredItem(ITEM, START, flag, entry_count=2)]
        assert store.list_by_verdict(Verdict.ALLOW, limit=10) == []

    def test_two_submissions_of_one_new_id_at_the_same_moment_store_it_once(
        self, open_store: OpenStore, close_store: Callable[[ModerationStore], None]
    ) -> None:
        both_ready = threading.Barrier(2)
        results: list[tuple[StoredItem, bool]] = []

        def submit_from(minutes: int) -> None:
            # Each caller brings an entry of its own, so the stored one is told apart.
            first_entry = scored_entry(
                "item-1", Verdict.FLAG, minutes_after_start(minutes)
            )
            store = open_store()
            try:
                both_ready.wait(timeout=10)
                results.append(store.submit_once(ITEM, START, first_entry))
            finally:
                close_store(store)

        threads = [threading.Thread(target=submit_from, args=(m,)) for m in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        assert sorted(is_new for _, is_new in results) == [False, True]
        assert results[0][0] == results[1][0]
        assert open_store().entries_for("item-1") == [results[0][0].latest]
