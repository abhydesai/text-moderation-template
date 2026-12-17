# Decisions

A dated log of decisions about this repo: what was chosen, and what was turned down or not
built.

## Keeping this log

- Add an entry when the user decides for or against something that someone might later
  question or redo, for example a feature that was considered and not built. Leave out
  routine implementation detail.
- Add new entries at the end. Don't edit old entries. To reverse a decision, add a new
  entry that names the one it replaces.
- Before proposing a new approach or feature, search this file for an earlier decision on
  it.
- When this file gets long, move the older entries to `docs/decisions/` and link to them
  from here.

## Entry format

```markdown
### YYYY-MM-DD: the decision in one sentence

- Why: the reason, in a sentence or two.
- Rejected or not built: what was turned down, and why.
```

## Log

### 2026-12-05: the project moderates text of any kind, and is not named for chat

- Why: the same pipeline serves a chat message, a comment and an article. Only the item's
  id, author and context differ, and the project treats all three as opaque.
- Rejected or not built: the name `chat-moderation-template`, and types named for a
  chat message. Splitting a long text into parts is not built.

### 2026-12-05: the classifier is OpenAI's Moderation API, and Google's is the named alternative

- Why: OpenAI's categories are all kinds of abuse, the API is free, it takes an API
  key, and it has a dated model that thresholds can be set against.
- Rejected or not built: Google's `documents:moderateText` as the built classifier. Its
  categories include topics such as Finance and Politics, and it needs a Google Cloud
  project. It is listed in the spec with what a classifier for it would do. Perspective
  API was not considered further because it shuts down on December 31, 2026. A
  classifier written or trained in the project, including a list of words, is not
  built.

### 2026-12-05: the dated model is used, and the policy names it

- Why: OpenAI's guide says the model behind the endpoint is upgraded and that thresholds
  on its scores may need recalibration. With the dated model named in the policy, a
  change of model needs a new policy version from the owner.
- Rejected or not built: `omni-moderation-latest`.

### 2026-12-05: the project is a library with a small command line

- Why: how an application calls the pipeline differs from one use to the next, and the
  command line lets a person run submit, the queue, a review and a history by hand.
- Rejected or not built: an HTTP service, and a library with no command line.

### 2026-12-05: a held item is retried, and after its retries a reviewer decides it

- Why: during an outage every item is held. Sending each to a reviewer at once would
  fill the queue with items that have no scores. An item that still fails after its
  retries needs a person.
- Rejected or not built: sending a held item to the review queue at once, and leaving
  it held with no way out. The policy sets the number of retries, 2 in the example;
  with 0, a first failure goes to review. A timer that calls `retry_held` is not built.

### 2026-12-05: a failure that is not the item's uses no retry

- Why: a key the provider refuses is a setup fault that a person has to fix. Counted as
  retries, it would send every item to the review queue with no scores.
- Rejected or not built: counting every failure as a retry, and a wait between an
  item's retries, which only delays the same result.

### 2026-12-05: a block threshold is optional per category

- Why: a block has no human look and no appeal, so the owner sets one only where that
  is acceptable. The example policy sets one on three categories so that every verdict
  can be reached, and marks its values as not calibrated.
- Rejected or not built: a block threshold required on every category, and an example
  policy with none.

### 2026-12-05: a known id with different content is refused

- Why: returning the stored verdict would let edited text keep the verdict its first
  version earned. The same content under the same id returns the stored verdict.
- Rejected or not built: returning the first verdict whatever the content.

### 2026-12-05: a small evaluation command is built, on a labelled set written for the project

- Why: weighing a false positive against a false negative needs the count of each at a
  candidate threshold. The command reads saved scores, so the checks need no key.
- Rejected or not built: no evaluation at all. A loader for a public labelled dataset
  is not built.

### 2026-12-05: the labelled set has harmful examples in five categories only

- Why: the set is committed in the repo, and it should not hold the most offensive
  kinds of text. Harassment, harassment/threatening, hate, hate/threatening and violence
  are enough to show how a threshold is chosen.
- Rejected or not built: harmful examples for the other eight categories, among them
  sexual/minors and self-harm/instructions.

### 2026-12-05: the classifier's categories keep the provider's names

- Why: OpenAI's thirteen categories and Google's sixteen do not correspond, so a policy
  is written for one classifier.
- Rejected or not built: one list of categories for every classifier.

### 2026-12-05: the queue, a review and a history need only the store

- Why: a reviewer has no use for the classifier's key, and should be able to decide
  flagged items while the classifier is down.
- Rejected or not built: these three operations on the pipeline, which cannot be built
  without a policy and a classifier.

### 2026-12-05: the review queue is a query over the flagged items

- Why: a separate queue is a second write that can fail apart from the verdict.
- Rejected or not built: a queue table or a broker. Assigning an item to a reviewer and
  a lock that expires are not built.

### 2026-12-05: the classifier is called inside the store's write transaction

- Why: it gives one classifier call and one entry per id when two submissions arrive
  together, with no lease or recovery worker.
- Rejected or not built: scoring first and inserting after, which can score one id
  twice. The cost is one submission at a time; a use with more traffic replaces the
  store. A retry is not scored inside the lock: its append is refused if another run
  added an entry first, at the cost of one classifier call.

### 2026-12-05: the OpenAI classifier is built on the OpenAI SDK

- Why: it is the client a production caller of the API uses.
- Rejected or not built: an HTTP client written by hand, with `httpx` or with the
  standard library.

### 2026-12-05: audit entries hold no text

- Why: erasing an item's text must not need a change to a log that is only added to.
- Rejected or not built: a copy of the text in each entry. A reviewer's note is stored
  as written, so it is the one field a person can put text into.

### 2026-12-05: a pull request stays under 700 changed lines

- Why: a reviewer given too much to read at once can make mistakes.
- Rejected or not built: one pull request per stage of the build whatever its size.
  Stage 2 alone would have passed the limit.

### 2026-12-05: the review runs by hand, not from a workflow on each pull request

- Why: a repo made from the template inherits the workflow, and without the two model
  keys in its Actions secrets the review fails on the first pull request. The review
  by hand in `docs/agents/REVIEW.md` is the one path.
- Rejected or not built: keeping the workflow; a guard that skips the review when the
  keys are missing.

### 2026-12-06: Add the community files from agent-repo-template 2026-12-06.1

- Why: the repo is public, and GitHub's Community standards checklist looks for a code of
  conduct, a contributing guide, a security policy, issue templates and a pull request
  template. All five were added; security reports go through GitHub's private
  vulnerability reporting.
- Rejected or not built: an email or forwarding address for reports, since the maintainer
  is one person; the Contributor Covenant, whose promise to investigate every report one
  person cannot keep.

### 2026-12-17: what an application does on flag and hold is the adopter's choice

- Why: the project delivers nothing, and the application acts on the verdict. The spec
  said that flag and hold both withhold the text, which for a chat makes an outage of
  the classifier an outage of the chat.
- Rejected or not built: the spec saying that flag and hold withhold the text.

### 2026-12-17: a caller learns a later verdict from the item's history

- Why: `ModerationRecords.history` and the `history` command already read an item's
  entries by its id without the write lock, and the last entry is the current verdict.
  The spec named only submitting the whole item again.
- Rejected or not built: a new read that returns the current verdict alone.

### 2026-12-17: a failure of the provider uses no retry

- Why: a timeout, a failed connection, a rate limit and a 5xx status are not faults of
  the item. Counted as retries, two runs of `retry_held` during an outage used up every
  held item's retries and sent the backlog to reviewers with no scores.
- The provider's failures are the codes `timeout`, `unreachable`, `http_429` and any
  5xx status. Their entry is hold with a basis of its own, `PROVIDER_FAILURE`, which
  the count of retries and a review item's `attempts` leave out. An item stays held
  for as long as such failures last, with no limit.
- This widens the 2026-12-05 entry "a failure that is not the item's uses no retry",
  which covers a key the provider refuses. That case is as it was: the run stops.
- Rejected or not built: a limit on how long an item stays held, and a wait between
  retries.

### 2026-12-17: an item's id is claimed first, and the classifier is called outside the write lock

- Why: with the classifier called inside the store's write transaction, one slow call
  made every other submission and every review wait. The call was also part of the
  store's interface, as a callback of `submit_once`, so another store inherited it.
- `submit` writes a new item with a first entry of hold, with the basis `CLAIM`, in
  one short transaction. It then calls the classifier with no lock held and appends
  the verdict with `append_entry`. A second submission of the id meanwhile gets hold.
  `submit_once` takes the first entry in place of the callback and says whether it
  stored the item.
- A claim whose process ends before the verdict is appended stays held, and
  `retry_held` scores it. The claim's entry is not a retry and not an attempt.
- This replaces the 2026-12-05 entry "the classifier is called inside the store's
  write transaction". One id is still stored once. It can be scored twice when a
  `retry_held` run takes a claim whose first call is still running; one of the two
  appends is refused.
- Rejected or not built: a lease on a claim and a recovery worker.
