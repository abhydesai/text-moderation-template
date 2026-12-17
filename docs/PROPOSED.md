# Proposed

A dated list of what has been proposed for this repo and not yet agreed: a feature, a
fix or a change that someone raised and that may or may not be done.

## Keeping this list

- Add an entry when something is proposed and put off, so that it is not forgotten.
- Add new entries at the end.
- When the user agrees to a proposal, create its file in `docs/work/` and delete the
  entry here.
- When the user turns a proposal down, add an entry to `docs/DECISIONS.md` and delete
  the entry here.
- Before proposing something, search this file for an earlier entry on it.

## Entry format

```markdown
### YYYY-MM-DD: what is proposed, in one sentence

- Why: the reason, in a sentence or two.
```

## List

### 2026-12-17: the spec says that what a caller does on flag and hold is the adopter's choice, and an item's verdict can be read by its id

- Why: the spec says flag and hold both withhold the text, which for a chat makes an
  outage of the classifier an outage of the chat. A caller learns a later verdict only
  by submitting the whole item again, so a reviewer's allow reaches the application only
  if the adopter builds that polling.

### 2026-12-17: a failure of the provider as a whole leaves an item held and uses no retry

- Why: a timeout, a connection failure, a rate limit and a 5xx status are not faults of
  the item. During an outage, two runs of `retry_held` use up every held item's retries
  and send the backlog to reviewers with no scores, and a flagged item is not scored
  again. This would widen the 2026-12-05 entry "a failure that is not the item's uses no
  retry" in `docs/DECISIONS.md`.

### 2026-12-17: an item's id is claimed in a short transaction, and the classifier is called outside the store's write lock

- Why: with the classifier called inside the lock, one slow call makes every other
  submission and every review wait, and the callback is part of the store's interface,
  so another store inherits it. This would replace the 2026-12-05 entry "the classifier
  is called inside the store's write transaction" in `docs/DECISIONS.md`.
