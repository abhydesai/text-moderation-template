"""`ModerationPipeline`: takes a submitted item to its first verdict."""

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
    r"timeout|unreachable|http_\d{3}|malformed_response|category_mismatch|invalid_score"
)


class ModerationPipeline:
    """Normalises, scores and decides a submitted item, and stores the verdict."""

    def __init__(
        self,
        classifier: Classifier,
        policy: Policy,
        store: ModerationStore,
        normalise: Callable[[str], str] = normalise_text,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        _refuse_a_policy_for_another_classifier(policy, classifier)
        self._classifier = classifier
        self._policy = policy
        self._store = store
        self._normalise = normalise
        self._now = now

    def submit(self, item: TextItem) -> AuditEntry:
        """Return the item's current entry, scoring the item only if its id is new."""
        for field in ("item_id", "author_id", "context_id"):
            if not getattr(item, field):
                raise InvalidItem(f"`{field}` is empty")
        stored = self._store.submit_once(item, self._now(), lambda: self._evaluate(item))
        return stored.latest

    def _evaluate(self, item: TextItem) -> AuditEntry:
        normalised = self._normalise(item.text)
        if not normalised:
            raise InvalidItem("the text is empty after normalising")
        try:
            scores = self._valid_scores(normalised)
        except ClassifierNotSetUp as error:
            return self._failure_entry(
                item.item_id, Verdict.HOLD, Basis.CLASSIFIER_NOT_SET_UP, error.reason
            )
        except ClassifierError as error:
            # This is the item's first failure, so it has a retry left if there is one.
            verdict = Verdict.HOLD if self._policy.retries >= 1 else Verdict.FLAG
            return self._failure_entry(
                item.item_id, verdict, Basis.CLASSIFIER_FAILURE, error.reason
            )
        verdict, reasons = decide(scores.by_category, self._policy)
        return AuditEntry(
            item_id=item.item_id,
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
        """Score the text, or raise a `ClassifierError` whose reason is a failure code."""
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

    def _failure_entry(
        self, item_id: str, verdict: Verdict, basis: Basis, failure: str
    ) -> AuditEntry:
        return AuditEntry(
            item_id=item_id,
            at=self._now(),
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


def _refuse_a_policy_for_another_classifier(
    policy: Policy, classifier: Classifier
) -> None:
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
