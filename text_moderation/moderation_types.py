"""The data types, the classifier and store interfaces, and the errors."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class Verdict(StrEnum):
    """What happens to a text item."""

    ALLOW = "allow"
    FLAG = "flag"
    BLOCK = "block"
    HOLD = "hold"


class Basis(StrEnum):
    """What an audit entry's verdict rests on."""

    CLAIM = "claim"
    SCORES = "scores"
    CLASSIFIER_FAILURE = "classifier_failure"
    PROVIDER_FAILURE = "provider_failure"
    CLASSIFIER_NOT_SET_UP = "classifier_not_set_up"
    REVIEW = "review"


@dataclass(frozen=True)
class TextItem:
    """A piece of text to moderate. The author and the context are opaque ids."""

    item_id: str
    text: str
    author_id: str
    context_id: str


@dataclass(frozen=True)
class Scores:
    """A classifier's score per category, and the model its response reports."""

    by_category: Mapping[str, float]
    model_reported: str


@dataclass(frozen=True)
class CategoryThresholds:
    """One category's thresholds. A threshold that is `None` is never reached."""

    flag_at: float | None
    block_at: float | None


@dataclass(frozen=True)
class Policy:
    """The owner's thresholds, for one classifier and the model it is asked for."""

    version: str
    owner: str
    classifier: str
    model: str
    retries: int
    thresholds: Mapping[str, CategoryThresholds]


@dataclass(frozen=True)
class Reason:
    """A category whose score reached the threshold of the verdict."""

    category: str
    score: float
    threshold: float


@dataclass(frozen=True)
class AuditEntry:
    """One verdict on an item. `failure` is a failure code, not a message."""

    item_id: str
    at: datetime
    verdict: Verdict
    basis: Basis
    reasons: tuple[Reason, ...]
    scores: Mapping[str, float] | None
    classifier: str | None
    model_asked: str | None
    model_reported: str | None
    policy_version: str
    failure: str | None
    reviewer_id: str | None
    note: str | None


@dataclass(frozen=True)
class StoredItem:
    """An item as the store holds it, with its latest entry and its entry count."""

    item: TextItem
    received_at: datetime
    latest: AuditEntry
    entry_count: int


@dataclass(frozen=True)
class ReviewItem:
    """What a reviewer sees for a flagged item. An unscored item has no scores."""

    item_id: str
    author_id: str
    context_id: str
    text: str
    received_at: datetime
    flagged_at: datetime
    scores: Mapping[str, float] | None
    reasons: tuple[Reason, ...]
    classifier: str
    model_asked: str
    policy_version: str
    failure: str | None
    attempts: int


class ClassifierError(Exception):
    """A classifier could not score a text. `reason` is a failure code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ClassifierNotSetUp(ClassifierError):
    """The provider refused the caller, for example a wrong key. No retry helps."""


class InvalidItem(Exception):
    """An item has an empty id, author or context, or no text after normalising."""


class InvalidPolicy(Exception):
    """A policy file cannot be used."""


class InvalidReview(Exception):
    """A review has a verdict other than allow or block, or no reviewer id."""


class PolicyMismatch(Exception):
    """The policy was written for another classifier, model or set of categories."""


class ConflictingItem(Exception):
    """A known id arrived with a different text, author or context."""


class ReviewNotPending(Exception):
    """The item is unknown, not flagged or already reviewed."""


class StoreBusy(Exception):
    """Another writer held the store's write lock past the wait."""


class Classifier(Protocol):
    """Scores a text per category. The categories keep the provider's names."""

    name: str
    model: str
    categories: frozenset[str]

    def score(self, text: str) -> Scores:
        """Return the scores of one text, or raise `ClassifierError`."""
        ...


class ModerationStore(Protocol):
    """Holds each item and its audit entries. No entry is changed or deleted."""

    def submit_once(
        self, item: TextItem, received_at: datetime, first_entry: AuditEntry
    ) -> tuple[StoredItem, bool]:
        """Store a new item with `first_entry`, or return the known one.

        The second value says whether this call stored the item. A known id is
        returned only when its text, author and context are the same; otherwise
        `ConflictingItem` is raised.
        """
        ...

    def find_item(self, item_id: str) -> StoredItem | None:
        """Return the stored item with this id, or `None`."""
        ...

    def append_entry(self, entry: AuditEntry, expected_entries: int) -> bool:
        """Append the entry only if its item has exactly `expected_entries` entries."""
        ...

    def list_by_verdict(self, verdict: Verdict, limit: int) -> list[StoredItem]:
        """Return the oldest `limit` items whose latest verdict is this one."""
        ...

    def entries_for(self, item_id: str) -> list[AuditEntry]:
        """Return an item's entries in the order they were appended."""
        ...
