"""The store in one SQLite file: the items and their audit entries."""

import json
import sqlite3
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime

from text_moderation.moderation_types import (
    AuditEntry,
    Basis,
    ConflictingItem,
    Reason,
    StoreBusy,
    StoredItem,
    TextItem,
    Verdict,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    author_id TEXT NOT NULL,
    context_id TEXT NOT NULL,
    received_at TEXT NOT NULL,
    latest_verdict TEXT NOT NULL,
    entry_count INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS items_by_verdict
    ON items (latest_verdict, received_at, item_id);
CREATE TABLE IF NOT EXISTS audit_entries (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    at TEXT NOT NULL,
    verdict TEXT NOT NULL,
    basis TEXT NOT NULL,
    reasons TEXT NOT NULL,
    scores TEXT,
    classifier TEXT,
    model_asked TEXT,
    model_reported TEXT,
    policy_version TEXT NOT NULL,
    failure TEXT,
    reviewer_id TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS audit_entries_by_item ON audit_entries (item_id, sequence);
CREATE TRIGGER IF NOT EXISTS audit_entries_refuse_update
    BEFORE UPDATE ON audit_entries
    BEGIN SELECT RAISE(ABORT, 'an audit entry is not changed'); END;
CREATE TRIGGER IF NOT EXISTS audit_entries_refuse_delete
    BEFORE DELETE ON audit_entries
    BEGIN SELECT RAISE(ABORT, 'an audit entry is not deleted'); END;
-- `INSERT OR REPLACE` on a used sequence number fires neither trigger above.
CREATE TRIGGER IF NOT EXISTS audit_entries_refuse_replace
    BEFORE INSERT ON audit_entries
    WHEN EXISTS (SELECT 1 FROM audit_entries WHERE sequence = NEW.sequence)
    BEGIN SELECT RAISE(ABORT, 'an audit entry is not replaced'); END;
"""

_ENTRY_COLUMNS = (
    "item_id, at, verdict, basis, reasons, scores, classifier, model_asked, "
    "model_reported, policy_version, failure, reviewer_id, note"
)

# Each item with its latest entry, the one with the highest sequence number.
_STORED_ITEMS = """
SELECT items.text, items.author_id, items.context_id, items.received_at,
    items.entry_count, audit_entries.*
FROM items JOIN audit_entries ON audit_entries.sequence = (
    SELECT MAX(sequence) FROM audit_entries WHERE item_id = items.item_id
)
"""


class SqliteModerationStore:
    """A `ModerationStore` in one SQLite file. One object holds one connection."""

    def __init__(self, database_path: str, wait_seconds: float = 30.0) -> None:
        # With `isolation_level=None` the module starts no transaction of its own.
        self._connection = sqlite3.connect(
            database_path, timeout=wait_seconds, isolation_level=None
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.executescript(_SCHEMA)

    def close(self) -> None:
        """Close the connection."""
        self._connection.close()

    def submit_once(
        self,
        item: TextItem,
        received_at: datetime,
        evaluate: Callable[[], AuditEntry],
    ) -> StoredItem:
        """Store a new item with the entry `evaluate` gives, or return the known one."""
        received_at_text = _time_to_text(received_at)
        with self._write_lock():
            known = self.find_item(item.item_id)
            if known is not None:
                if known.item != item:
                    raise ConflictingItem(item.item_id)
                return known
            entry = evaluate()
            self._connection.execute(
                "INSERT INTO items VALUES (?, ?, ?, ?, ?, ?, 1)",
                (
                    item.item_id,
                    item.text,
                    item.author_id,
                    item.context_id,
                    received_at_text,
                    entry.verdict,
                ),
            )
            self._insert_entry(entry)
            return StoredItem(item, received_at, entry, entry_count=1)

    def find_item(self, item_id: str) -> StoredItem | None:
        """Return the stored item with this id, or `None`."""
        row = self._connection.execute(
            f"{_STORED_ITEMS} WHERE items.item_id = ?", (item_id,)
        ).fetchone()
        return None if row is None else _stored_item(row)

    def append_entry(self, entry: AuditEntry, expected_entries: int) -> bool:
        """Append the entry only if its item has exactly `expected_entries` entries."""
        with self._write_lock():
            row = self._connection.execute(
                "SELECT entry_count FROM items WHERE item_id = ?", (entry.item_id,)
            ).fetchone()
            if row is None or row["entry_count"] != expected_entries:
                return False
            self._insert_entry(entry)
            self._connection.execute(
                "UPDATE items SET latest_verdict = ?, entry_count = entry_count + 1 "
                "WHERE item_id = ?",
                (entry.verdict, entry.item_id),
            )
            return True

    def list_by_verdict(self, verdict: Verdict, limit: int) -> list[StoredItem]:
        """Return the oldest `limit` items whose latest verdict is this one."""
        rows = self._connection.execute(
            f"{_STORED_ITEMS} WHERE items.latest_verdict = ? "
            "ORDER BY items.received_at, items.item_id LIMIT ?",
            (verdict, limit),
        )
        return [_stored_item(row) for row in rows]

    def entries_for(self, item_id: str) -> list[AuditEntry]:
        """Return an item's entries in the order they were appended."""
        rows = self._connection.execute(
            "SELECT * FROM audit_entries WHERE item_id = ? ORDER BY sequence", (item_id,)
        )
        return [_audit_entry(row) for row in rows]

    @contextmanager
    def _write_lock(self) -> Generator[None]:
        """One transaction that holds the write lock from its start."""
        self._begin_or_commit("BEGIN IMMEDIATE")
        try:
            yield
            self._begin_or_commit("COMMIT")
        except BaseException:
            # SQLite has already rolled back after some errors, such as a full disk.
            if self._connection.in_transaction:
                self._connection.execute("ROLLBACK")
            raise

    def _begin_or_commit(self, statement: str) -> None:
        try:
            self._connection.execute(statement)
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise StoreBusy("another writer held the write lock") from error
            raise

    def _insert_entry(self, entry: AuditEntry) -> None:
        scores = None if entry.scores is None else json.dumps(dict(entry.scores))
        reasons = [[r.category, r.score, r.threshold] for r in entry.reasons]
        self._connection.execute(
            f"INSERT INTO audit_entries ({_ENTRY_COLUMNS}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry.item_id,
                _time_to_text(entry.at),
                entry.verdict,
                entry.basis,
                json.dumps(reasons),
                scores,
                entry.classifier,
                entry.model_asked,
                entry.model_reported,
                entry.policy_version,
                entry.failure,
                entry.reviewer_id,
                entry.note,
            ),
        )


def _time_to_text(time: datetime) -> str:
    """UTC with microseconds, so that the order of the text is the order of the times."""
    if time.tzinfo is None:
        raise ValueError("a time needs a timezone")
    return time.astimezone(UTC).isoformat(timespec="microseconds")


def _stored_item(row: sqlite3.Row) -> StoredItem:
    return StoredItem(
        item=TextItem(row["item_id"], row["text"], row["author_id"], row["context_id"]),
        received_at=datetime.fromisoformat(row["received_at"]),
        latest=_audit_entry(row),
        entry_count=row["entry_count"],
    )


def _audit_entry(row: sqlite3.Row) -> AuditEntry:
    return AuditEntry(
        item_id=row["item_id"],
        at=datetime.fromisoformat(row["at"]),
        verdict=Verdict(row["verdict"]),
        basis=Basis(row["basis"]),
        reasons=tuple(Reason(*reason) for reason in json.loads(row["reasons"])),
        scores=None if row["scores"] is None else json.loads(row["scores"]),
        classifier=row["classifier"],
        model_asked=row["model_asked"],
        model_reported=row["model_reported"],
        policy_version=row["policy_version"],
        failure=row["failure"],
        reviewer_id=row["reviewer_id"],
        note=row["note"],
    )
