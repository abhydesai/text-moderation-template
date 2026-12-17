# Call the classifier outside the store's write lock

Status: planned

## What and why

The classifier is called inside the store's write transaction. One slow call makes
every other submission and every review wait. The call is also part of the store's
interface, as the `evaluate` callback of `submit_once`, so another store inherits it.

The user agreed on 2026-12-17 that an item's id is claimed in a short transaction and
the classifier is called outside the write lock. This replaces the 2026-12-05 entry
"the classifier is called inside the store's write transaction" in
`docs/DECISIONS.md`.

## Spec

- `submit` claims a new id in one short transaction: the store writes the item with a
  first entry whose verdict is hold. The lock is released before the classifier is
  called.
- The classifier is called with no lock held. The entry of its verdict is then
  appended with `append_entry`, which refuses it if another run added an entry first,
  as a retry's append is refused now.
- A second submission of the same id while the call runs finds the claim and gets
  hold. A known id with other text, author or context is refused as a conflict, as
  now.
- A claim whose process ends before the verdict is appended stays held, and
  `retry_held` scores it like any held item. No lease and no recovery worker is added.
- The claim's entry does not count as a retry.
- `ModerationStore.submit_once` no longer takes the `evaluate` callback.
- A review and a read no longer wait on a classifier call.

## Plan

- [ ] 1. `moderation_types.py` and `sqlite_moderation_store.py`: the claim in place of
      `submit_once` with a callback. Proof: tests that two claims of one id give one
      item, and that a claim with other text is refused.
- [ ] 2. `moderation_pipeline.py`: `submit` as claim, call, append. Proof: tests with
      a classifier that waits, that a review and a second submission return while the
      call runs, that the second submission gets hold, that one id gets one classifier
      call, and that a claim left with no verdict is scored by `retry_held`. The tests
      wait on events and not on time.
- [ ] 3. `docs/SPEC.md` and `docs/spec/pipeline.md` say the new path of an item and
      its rules, and the "At scale" rows on the write lock are brought in line. An
      entry in `docs/DECISIONS.md` and one in `CHANGELOG.md`. Then this file is
      deleted with its row in the README's file table.

## Open questions

None.

## Notes for the next session

Nothing is built yet. Start at step 1. The count of retries in
`moderation_pipeline.py` counts only entries with the basis `CLASSIFIER_FAILURE`; an
entry of a provider's failure has the basis `PROVIDER_FAILURE` and is left out. How the claim's entry is told apart, such as a basis of its own,
is settled in step 1.
