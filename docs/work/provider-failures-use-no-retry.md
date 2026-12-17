# A failure of the provider uses no retry

Status: planned

## What and why

A timeout, a connection failure, a rate limit and a 5xx status are not faults of the
item. Today each one uses one of the item's retries. During an outage, two runs of
`retry_held` use up every held item's retries and send the backlog to reviewers with
no scores, and a flagged item is not scored again.

The user agreed on 2026-12-17 that a failure of the provider as a whole leaves an item
held and uses no retry. This widens the 2026-12-05 entry "a failure that is not the
item's uses no retry" in `docs/DECISIONS.md`, which covers a key the provider refuses.

## Spec

- The provider's failures are the classifier's codes `timeout`, `unreachable`,
  `http_429` and `http_5xx` for any 5xx status.
- In `submit` and in `retry_held`, such a failure gives the item a hold entry that is
  not counted as a retry.
- Every other failure counts as now: `malformed_response`, `category_mismatch`,
  `invalid_score`, another `http_<status>` and an unexpected error use a retry, and
  the item is flagged when none is left.
- An item stays held for as long as the provider's failures last, with no limit.
- `ClassifierNotSetUp` stays as it is.

## Plan

- [ ] 1. `moderation_pipeline.py` and `moderation_types.py`: the hold entry of a
      provider's failure and the count that leaves it out. Proof: tests that an item
      which meets each of the four failures more often than the policy has retries
      stays held, in `submit` and in `retry_held`, and that an item's own failure is
      still flagged after its retries.
- [ ] 2. `docs/SPEC.md` and `docs/spec/pipeline.md` say which failures use a retry,
      with the rule for the tests of step 1, and the "At scale" rows on held items
      are brought in line. An entry in `docs/DECISIONS.md` and one in `CHANGELOG.md`.
      Then this file is deleted with its row in the README's file table.

## Open questions

None.

## Notes for the next session

Nothing is built yet. Start at step 1. How the entry is told apart from a counted
failure, such as a basis of its own, is settled there against "A classifier failure"
and "Retry" in `docs/spec/pipeline.md`.
