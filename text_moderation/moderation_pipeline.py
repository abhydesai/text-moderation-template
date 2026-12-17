"""`ModerationPipeline`: scores a submitted item, and scores held items again."""

import re
from collections.abc import Callable
from datetime import datetime

from text_moderation.moderation_types import (
    AuditEntry,
    Basis,
    Classifier,
    ClassifierError,
    ClassifierNotSetUp,
    InvalidItem,
    ModerationStore,
    Policy,
    PolicyMismatch,
    Scores,
    TextItem,
    Verdict,
)
from text_moderation.normalise_text import normalise_text
from text_moderation.threshold_policy import decide
from text_moderation.utc_clock import utc_now

# The codes a classifier may give. Every `unexpected_` code is built here.
_CLASSIFIER_CODE = re.compile(
    r"timeout|unreachable|http_\d{3}|malformed_response|missing_key"
    r"|category_mismatch|invalid_score"
)
# The codes of a failure of the provider as a whole, which is not a fault of the item.
_PROVIDER_FAILURE_CODE = re.compile(r"timeout|unreachable|http_429|http_5\d\d")


class ModerationPipeline:
    """Normalises, scores and decides an item, and stores each verdict as an entry."""

    def __init__(
        self,
        classifier: Classifier,
        policy: Policy,
        store: ModerationStore,
        normalise: Callable[[str], str] = normalise_text,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        refuse_a_policy_for_another_classifier(policy, classifier)
        self._classifier = classifier
        self._policy = policy
        self._store = store
        self._normalise = normalise
        self._now = now

    def submit(self, item: TextItem) -> AuditEntry:
        """Return the item's current entry, scoring the item only if its id is new.

        A new id is claimed first, as a held item, and the classifier is called after
        the store has released its write lock. A claim whose verdict is never appended,
        because the process ended or the store was busy, stays held for `retry_held`.
        """
        for field in ("item_id", "author_id", "context_id"):
            if not getattr(item, field):
                raise InvalidItem(f"`{field}` is empty")
        # A known id is answered or refused by the store below, whatever its text
        # normalises to. This read takes no lock.
        is_known = self._store.find_item(item.item_id) is not None
        normalised = self._normalise(item.text)
        if not normalised and not is_known:
            raise InvalidItem("the text is empty after normalising")
        received_at = self._now()
        claim = self._claim_entry(item.item_id, received_at)
        stored, is_new = self._store.submit_once(item, received_at, claim)
        if not is_new:
            return stored.latest
        entry = self._first_verdict(item.item_id, normalised)
        if self._store.append_entry(entry, expected_entries=1):
            return entry
        # A `retry_held` run took the claim and appended its entry first.
        current = self._store.find_item(item.item_id)
        assert current is not None, "a claimed item is never deleted"
        return current.latest

    def retry_held(self, limit: int) -> list[AuditEntry]:
        """Score the oldest `limit` held items again and return the entries appended.

        A classifier that is not set up ends the run with `ClassifierNotSetUp`.
        """
        if limit < 1:
            raise ValueError("`limit` is below 1")
        appended = []
        for held in self._store.list_by_verdict(Verdict.HOLD, limit):
            entry = self._retry(held.item)
            # Another run that got to the item first has changed its entry count.
            if self._store.append_entry(entry, held.entry_count):
                appended.append(entry)
        return appended

    def _first_verdict(self, item_id: str, normalised: str) -> AuditEntry:
        try:
            return self._scored_entry(item_id, normalised)
        except ClassifierNotSetUp as error:
            return self._failure_entry(
                item_id, Verdict.HOLD, Basis.CLASSIFIER_NOT_SET_UP, error.reason
            )
        except ClassifierError as error:
            return self._failure_entry_for(item_id, error.reason, at_retry=False)

    def _retry(self, item: TextItem) -> AuditEntry:
        try:
            return self._scored_entry(item.item_id, self._normalise(item.text))
        except ClassifierNotSetUp:
            raise
        except ClassifierError as error:
            return self._failure_entry_for(item.item_id, error.reason, at_retry=True)

    def _scored_entry(self, item_id: str, normalised: str) -> AuditEntry:
        scores = self._valid_scores(normalised)
        verdict, reasons = decide(scores.by_category, self._policy)
        return AuditEntry(
            item_id=item_id,
            at=self._now(),
            verdict=verdict,
            basis=Basis.SCORES,
            reasons=reasons,
            scores=dict(scores.by_category),
            classifier=self._classifier.name,
            model_asked=self._classifier.model,
            model_reported=scores.model_reported,
            policy_version=self._policy.version,
            failure=None,
            reviewer_id=None,
            note=None,
        )

    def _valid_scores(self, text: str) -> Scores:
        """Score the text, or raise a `ClassifierError` whose reason is a failure code.

        The error raised has no link to the classifier's own, whose message may quote
        the text: it is made from the code alone and raised outside the handler.
        """
        try:
            return self._checked_scores(text)
        except ClassifierNotSetUp as error:
            failure: ClassifierError = ClassifierNotSetUp(error.reason)
        except ClassifierError as error:
            failure = ClassifierError(error.reason)
        raise failure

    def _checked_scores(self, text: str) -> Scores:
        """As `_valid_scores`, but the error is chained to the classifier's own."""
        try:
            scores = self._classifier.score(text)
        except ClassifierNotSetUp as error:
            raise ClassifierNotSetUp(_failure_code(error)) from error
        # Any exception from `score` is a failure, whatever its class.
        except Exception as error:
            raise ClassifierError(_failure_code(error)) from error
        if scores.by_category.keys() != self._policy.thresholds.keys():
            raise ClassifierError("category_mismatch")
        if not all(_is_a_score(score) for score in scores.by_category.values()):
            raise ClassifierError("invalid_score")
        return scores

    def _failure_entry_for(
        self, item_id: str, failure: str, at_retry: bool
    ) -> AuditEntry:
        """Hold on a failure of the provider, which uses no retry. On any other, hold
        while the item has a retry left, counting this failure, and flag after."""
        if _PROVIDER_FAILURE_CODE.fullmatch(failure):
            return self._failure_entry(
                item_id, Verdict.HOLD, Basis.PROVIDER_FAILURE, failure
            )
        # A new item has no earlier failure. A claim and a provider's failure each have
        # a basis of their own, so neither is counted.
        earlier = self._store.entries_for(item_id) if at_retry else []
        earlier_failures = sum(
            entry.basis is Basis.CLASSIFIER_FAILURE for entry in earlier
        )
        has_a_retry_left = earlier_failures + 1 <= self._policy.retries
        verdict = Verdict.HOLD if has_a_retry_left else Verdict.FLAG
        return self._failure_entry(item_id, verdict, Basis.CLASSIFIER_FAILURE, failure)

    def _claim_entry(self, item_id: str, at: datetime) -> AuditEntry:
        return self._unscored_entry(item_id, at, Verdict.HOLD, Basis.CLAIM, None)

    def _failure_entry(
        self, item_id: str, verdict: Verdict, basis: Basis, failure: str
    ) -> AuditEntry:
        return self._unscored_entry(item_id, self._now(), verdict, basis, failure)

    def _unscored_entry(
        self,
        item_id: str,
        at: datetime,
        verdict: Verdict,
        basis: Basis,
        failure: str | None,
    ) -> AuditEntry:
        return AuditEntry(
            item_id=item_id,
            at=at,
            verdict=verdict,
            basis=basis,
            reasons=(),
            scores=None,
            classifier=self._classifier.name,
            model_asked=self._classifier.model,
            model_reported=None,
            policy_version=self._policy.version,
            failure=failure,
            reviewer_id=None,
            note=None,
        )


def refuse_a_policy_for_another_classifier(
    policy: Policy, classifier: Classifier
) -> None:
    """Raise `PolicyMismatch` unless the classifier, model and categories are equal."""
    if policy.classifier != classifier.name:
        raise PolicyMismatch(
            f"the policy is for the classifier `{policy.classifier}`, "
            f"not `{classifier.name}`"
        )
    if policy.model != classifier.model:
        raise PolicyMismatch(
            f"the policy is for the model `{policy.model}`, not `{classifier.model}`"
        )
    if policy.thresholds.keys() != classifier.categories:
        different = sorted(policy.thresholds.keys() ^ classifier.categories)
        raise PolicyMismatch(
            f"the policy and the classifier differ on the categories {different}"
        )


def _failure_code(error: Exception) -> str:
    """The code a classifier gave, or one built from the exception's class.

    A reason that is not a failure code may quote the text, so it is not kept.
    """
    reason = getattr(error, "reason", None)
    if (
        isinstance(error, ClassifierError)
        and isinstance(reason, str)
        and _CLASSIFIER_CODE.fullmatch(reason)
    ):
        return reason
    return f"unexpected_{type(error).__name__}"


def _is_a_score(value: object) -> bool:
    # A boolean is an `int` in Python, so it is refused by name.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    # A number that is not finite is not from 0 to 1 either.
    return 0 <= value <= 1
