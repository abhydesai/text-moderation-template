"""`ModerationRecords`: the review queue, a reviewer's verdict and an item's history."""

from collections.abc import Callable
from datetime import datetime

from text_moderation.moderation_types import (
    AuditEntry,
    Basis,
    InvalidReview,
    ModerationStore,
    ReviewItem,
    ReviewNotPending,
    StoredItem,
    Verdict,
)
from text_moderation.utc_clock import utc_now

_ATTEMPT_BASES = (Basis.SCORES, Basis.CLASSIFIER_FAILURE)


class ModerationRecords:
    """Reads the store for a reviewer and appends a reviewer's verdict.

    It needs no classifier, no policy and no key.
    """

    def __init__(
        self, store: ModerationStore, now: Callable[[], datetime] = utc_now
    ) -> None:
        self._store = store
        self._now = now

    def pending_reviews(self, limit: int) -> list[ReviewItem]:
        """Return the oldest `limit` flagged items, each with what a reviewer sees."""
        if limit < 1:
            raise ValueError("`limit` is below 1")
        flagged = self._store.list_by_verdict(Verdict.FLAG, limit)
        return [self._review_item(stored) for stored in flagged]

    def review(
        self,
        item_id: str,
        reviewer_id: str,
        verdict: Verdict,
        note: str | None = None,
    ) -> AuditEntry:
        """Append a reviewer's allow or block to a flagged item and return the entry."""
        if verdict not in (Verdict.ALLOW, Verdict.BLOCK):
            raise InvalidReview("a review's verdict is allow or block")
        if not reviewer_id:
            raise InvalidReview("`reviewer_id` is empty")
        stored = self._store.find_item(item_id)
        if stored is None:
            raise ReviewNotPending(f"the item `{item_id}` is unknown")
        if stored.latest.verdict is not Verdict.FLAG:
            raise ReviewNotPending(f"the item `{item_id}` is not waiting for a review")
        entry = AuditEntry(
            item_id=item_id,
            at=self._now(),
            verdict=verdict,
            basis=Basis.REVIEW,
            reasons=(),
            scores=None,
            classifier=None,
            model_asked=None,
            model_reported=None,
            policy_version=stored.latest.policy_version,
            failure=None,
            reviewer_id=reviewer_id,
            note=note,
        )
        # Another review that got to the item first has changed its entry count.
        if not self._store.append_entry(entry, stored.entry_count):
            raise ReviewNotPending(f"the item `{item_id}` was reviewed just before")
        return entry

    def history(self, item_id: str) -> list[AuditEntry]:
        """Return the item's entries, oldest first. An unknown item has none."""
        return self._store.entries_for(item_id)

    def _review_item(self, stored: StoredItem) -> ReviewItem:
        flag = stored.latest
        if flag.classifier is None or flag.model_asked is None:
            # Only a review's entry names neither, and a review never gives flag.
            raise ValueError(f"the flag of `{flag.item_id}` names no classifier")
        attempts = sum(
            entry.basis in _ATTEMPT_BASES
            for entry in self._store.entries_for(flag.item_id)
        )
        return ReviewItem(
            item_id=stored.item.item_id,
            author_id=stored.item.author_id,
            context_id=stored.item.context_id,
            text=stored.item.text,
            received_at=stored.received_at,
            flagged_at=flag.at,
            scores=flag.scores,
            reasons=flag.reasons,
            classifier=flag.classifier,
            model_asked=flag.model_asked,
            policy_version=flag.policy_version,
            failure=flag.failure,
            attempts=attempts,
        )
