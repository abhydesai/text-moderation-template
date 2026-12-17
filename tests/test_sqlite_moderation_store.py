"""The SQLite store: the contract, rule 21 and the failure between two writes."""

import sqlite3
import threading
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

import pytest

from tests.moderation_store_contract import (
    ITEM,
    START,
    ModerationStoreContract,
    OpenStore,
    minutes_after_start,
    review_entry,
    scored_entry,
    submit,
)
from text_moderation.moderation_types import (
    ModerationStore,
    StoreBusy,
    TextItem,
    Verdict,
)
from text_moderation.sqlite_moderation_store import SqliteModerationStore


@pytest.fixture
def database_path(tmp_path: Path) -> str:
    return str(tmp_path / "moderation.db")


@pytest.fixture
def store(database_path: str) -> Iterator[SqliteModerationStore]:
    store = SqliteModerationStore(database_path)
    yield store
    store.close()


class TestSqliteModerationStoreContract(ModerationStoreContract):
    @pytest.fixture
    def open_store(self, database_path: str) -> Iterator[OpenStore]:
        opened: list[tuple[SqliteModerationStore, int]] = []

        def open_store(wait_seconds: float = 30.0) -> SqliteModerationStore:
            store = SqliteModerationStore(database_path, wait_seconds)
            opened.append((store, threading.get_ident()))
            return store

        yield open_store
        # SQLite lets only the thread that opened a connection close it.
        for store, thread in opened:
            if thread == threading.get_ident():
                store.close()

    @pytest.fixture
    def close_store(self) -> Callable[[ModerationStore], None]:
        def close_store(store: ModerationStore) -> None:
            assert isinstance(store, SqliteModerationStore)
            store.close()

        return close_store


REPLACE = (
    "INSERT OR REPLACE INTO audit_entries (sequence, item_id, at, verdict, basis, "
    "reasons, policy_version) VALUES (1, 'item-1', '', 'allow', 'scores', '[]', '1')"
)


@pytest.mark.parametrize(
    "statement",
    ["UPDATE audit_entries SET verdict = 'allow'", "DELETE FROM audit_entries", REPLACE],
    ids=["an update", "a delete", "a replacement"],
)
def test_an_audit_entry_refuses(
    store: SqliteModerationStore, database_path: str, statement: str
) -> None:
    stored = submit(store, ITEM, Verdict.FLAG)
    connection = sqlite3.connect(database_path)
    with pytest.raises(sqlite3.IntegrityError, match="an audit entry is not"):
        connection.execute(statement)
    connection.close()
    assert store.entries_for("item-1") == [stored.latest]
    assert store.find_item("item-1") == stored


# After `RAISE(ROLLBACK)` SQLite has ended the transaction itself.
@pytest.mark.parametrize("action", ["ABORT", "ROLLBACK"])
def test_a_failure_between_the_entrys_insert_and_the_items_update_leaves_neither(
    store: SqliteModerationStore, database_path: str, action: str
) -> None:
    stored = submit(store, ITEM, Verdict.FLAG)
    connection = sqlite3.connect(database_path)
    connection.execute(
        "CREATE TRIGGER fail_the_update BEFORE UPDATE ON items "
        f"BEGIN SELECT RAISE({action}, 'the update failed'); END"
    )
    connection.commit()
    connection.close()
    review = review_entry("item-1", Verdict.BLOCK, minutes_after_start(1))
    with pytest.raises(sqlite3.IntegrityError, match="the update failed"):
        store.append_entry(review, expected_entries=1)
    assert store.entries_for("item-1") == [stored.latest]
    assert store.find_item("item-1") == stored


def test_a_second_store_object_reads_what_the_first_wrote(
    store: SqliteModerationStore, database_path: str
) -> None:
    stored = submit(store, ITEM, Verdict.FLAG)
    second = SqliteModerationStore(database_path)
    assert second.find_item("item-1") == stored
    second.close()


def test_a_time_with_no_timezone_is_refused_and_nothing_is_written(
    store: SqliteModerationStore,
) -> None:
    no_timezone = datetime(2026, 1, 1, 12, 0)
    first_entry = scored_entry("item-1", Verdict.FLAG)
    with pytest.raises(ValueError, match="timezone"):
        store.submit_once(ITEM, no_timezone, first_entry)
    with pytest.raises(ValueError, match="timezone"):
        store.submit_once(ITEM, START, scored_entry("item-1", Verdict.FLAG, no_timezone))
    assert store.find_item("item-1") is None
    assert store.entries_for("item-1") == []
    stored = submit(store, ITEM, Verdict.FLAG)
    with pytest.raises(ValueError, match="timezone"):
        store.submit_once(ITEM, no_timezone, first_entry)
    with pytest.raises(ValueError, match="timezone"):
        store.append_entry(scored_entry("item-1", Verdict.ALLOW, no_timezone), 1)
    assert store.find_item("item-1") == stored
    assert stored.received_at == START


def test_a_writer_that_waits_past_the_limit_gets_store_busy(database_path: str) -> None:
    store = SqliteModerationStore(database_path)
    waiting = SqliteModerationStore(database_path, wait_seconds=0.05)
    other = TextItem("item-2", "other text", "author-1", "context-1")
    stored = submit(store, other, Verdict.FLAG)
    review = review_entry("item-2", Verdict.ALLOW, minutes_after_start(1))
    # Another connection holds the write lock, as a writer in the middle of a write.
    writer = sqlite3.connect(database_path, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    with pytest.raises(StoreBusy):
        waiting.submit_once(ITEM, START, scored_entry("item-1", Verdict.ALLOW))
    with pytest.raises(StoreBusy):
        waiting.append_entry(review, expected_entries=1)
    # A read does not wait for the write lock.
    assert waiting.find_item("item-2") == stored
    writer.execute("ROLLBACK")
    writer.close()
    assert waiting.find_item("item-1") is None
    assert waiting.append_entry(review, expected_entries=1) is True
    store.close()
    waiting.close()
