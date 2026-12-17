# Spec

How the whole app works. Update it in the same change that alters how the app works.

## Keeping this file short

This file stays an overview that can be read in one sitting. When a section grows past
about a page, move its detail to `docs/spec/<area>.md` and leave here a short summary with
a link to that file. A reader starts here and opens only the area files the task needs.

## What each section holds

- "What the app does": what the app is, who it is for and what it does for them.
- "How it works": the main parts of the app and how they connect, with an architecture
  diagram of the app whose file is in `docs/images/`.
- "Areas": one entry per area, with a short summary and a link to its file in
  `docs/spec/` if it has one.

## What the app does

`text-moderation-template` decides what happens to a piece of text that a person wrote
for other people to read: a chat message, a comment, an article. A caller submits the
text with its id and gets one of four verdicts back:

| Verdict | What it means |
|---|---|
| allow | The text can be delivered |
| flag | A human reviewer decides allow or block |
| block | The text is not to be delivered |
| hold | The text has no scores yet: it is being scored, or the classifier failed and the text is scored again later |

Flag and hold are not final. Whether the application withholds the text until the
later verdict or delivers it meanwhile is the adopter's choice. Withholding keeps
unreviewed text from its readers, and it makes an outage of the classifier an outage
of the application.

To reach a verdict the project normalises the text, gets a score per category from a
classifier, and compares the scores with the thresholds in a policy file. The classifier
is a hosted moderation model; the project builds none. Every verdict, retry and review
is written to an audit log that is only added to.

It moderates what people write. It is not a guardrail in front of a language model, and
it does not deliver anything: the application that calls it acts on the verdict.

The project is a template. Someone starts from it and changes it for their own use, so
it builds little, puts each part that differs between uses behind a swap point, and
lists what it leaves out and where each would attach. A swap point is a part with one
built choice that someone starting from the template is likely to replace.

## What is built

Update this section in the change that builds a part.

- The data types, the two interfaces and the errors.
- The normaliser.
- The policy: `load_policy`, `decide` and the example policy file.
- The SQLite store, and the tests of the store's contract, which another store can be
  run against.
- The pipeline: `submit` and `retry_held`, tested with a scripted classifier.
- The records: the review queue, a reviewer's verdict and an item's history.
- The OpenAI classifier, tested with the SDK answered from a script, and checked by
  hand against the real API.
- The command line, with `submit`, `retry-held`, `queue`, `review`, `history`,
  `evaluate` and `score-labelled-set`.
- The evaluation: the counts of a policy's errors on a labelled set, the labelled set
  of 100 made-up items, and the scores the example policy's model gave them.

## How it works

![A text item passes the normaliser, the classifier and the policy, and its verdict is stored with an audit entry](images/architecture.svg)

The project is a Python library with a small command line over it. An application
imports the library; a person uses the command line to run the same operations by hand.

| Part | What it does |
|---|---|
| Normaliser | Produces the text that is scored. The original text is kept unchanged |
| Classifier | Returns a score between 0 and 1 for each of its categories, or fails |
| Policy | A file with a version and an owner: an optional flag threshold and an optional block threshold per category, and the number of retries |
| Store | Holds each item and its audit entries. An item's current verdict is its latest entry |
| Pipeline | Connects the parts for a submission and a retry |
| Records | The review queue, a review and an item's history, read from the store alone |
| Evaluation | Counts, on a labelled set, what a policy's thresholds miss and what they catch wrongly |

The path of one item through `submit`:

1. The normaliser produces the scored text. Text of a new id that is empty after
   normalising is refused.
2. The pipeline claims the id: in one short transaction the store writes a new item
   with a first entry of hold. A known id with the same text, author and context
   returns its current verdict, and nothing else happens, so a second submission while
   the first is being scored gets hold. A known id with any of the three different is
   refused as a conflict.
3. The classifier scores the normalised text, with no lock of the store held. If it
   fails or returns scores that do
   not match the policy's categories, the verdict is hold while the item has a retry
   left, and flag, as unscored, when it has none. A failure of the provider as a whole
   (a timeout, no connection, a rate limit or a 5xx status) gives hold and uses no
   retry.
4. Otherwise the policy decides: a score at or above a category's block threshold gives
   block; if none, a score at or above a flag threshold gives flag; if none, allow.
5. The verdict is appended to the item as its second audit entry and returned. A
   claim whose process ends before that stays held, and `retry_held` scores it.

A caller that got hold or flag learns the later verdict by reading the item's history
by its id, with `ModerationRecords.history` or the `history` command. The last entry is
the current verdict, and the read does not take the write lock. Submitting the same
item again also returns the current verdict.

Three more operations work on stored items:

- `retry_held` scores the oldest held items again. An item that fails again stays held
  until it has used the retries the policy gives. After the last failed retry it is
  flagged as unscored, so a reviewer decides it. A failure that is not the item's uses
  no retry. After a failure of the provider as a whole the item stays held and the run
  goes on. After a key the provider refuses the item stays held and the run stops with
  an error.
- The review queue is the set of items whose current verdict is flag, oldest first.
  There is no separate queue to write to, so a flagged item cannot miss it.
- `review` records a reviewer's allow or block for a flagged item. It can be done once.

The queue, a review and a history need only the store, so a reviewer can work with no
key and while the classifier is down.

### What a reviewer sees

For each item in the queue: the item's id, its author and the context it belongs to
(the conversation or the page); the text as written; when it was received and flagged;
every category's score, and for each category that reached the flag threshold, that
threshold; the classifier, the model and the policy version. For an unscored
item, the failure and the number of attempts take the place of the scores.

### Swap points

| Swap point | What is built |
|---|---|
| The classifier | OpenAI's Moderation API, with the dated model `omni-moderation-2024-09-26`. Google's `documents:moderateText` is the named alternative: it needs a classifier of its own and a policy written for its categories |
| The policy | An example policy file for OpenAI's categories, with values that are not calibrated |
| The normaliser | One function, written for English |
| The store | One SQLite file |
| The labelled set | About 100 made-up items, with harmful examples in five categories, and their saved scores |

## Features

| Feature | Kind |
|---|---|
| Submit an item once by id; the same item again returns its verdict without scoring | Core |
| A conflict when a known id arrives with different content | Core |
| The normaliser | Core |
| The classifier interface and the OpenAI classifier | Core |
| The policy file, its checks, and the decision | Core |
| Hold on a classifier failure, `retry_held`, and a flag as unscored after the last retry | Core |
| The review queue and a reviewer's verdict | Core |
| The audit log | Core |
| The store interface and the SQLite store | Core |
| The command line: submit, retry-held, queue, review, history, evaluate, score-labelled-set | Core |
| The queue, a review and a history with no key and no policy | Core |
| A check at start that the policy names the classifier, its model and exactly its categories | Core |
| The evaluation of a policy on the labelled set, from saved scores | Core |
| Tests of the store's contract that another store can be run against | Extra |

## Not built, and where each attaches

| Feature | Where it attaches |
|---|---|
| A classifier for Google's `documents:moderateText` | Another classifier. One document per call fits `score`; `confidence` is the score; `languageSupported: false` is a failure. It needs an OAuth token and its own policy file |
| A classifier trained or run by the project | Another classifier |
| A long text split into parts | A classifier that wraps another: it splits, scores each part and keeps the highest score per category |
| Images and other attachments | The item gains attachments, and the OpenAI classifier sends them as image inputs |
| Languages other than English | The normaliser and the classifier, with a policy per language |
| Harmful examples in the labelled set for the other eight categories | The labelled set |
| Strike counts and penalties for an author | A reader of the audit entries with a block verdict, by author |
| Appeals | A new operation on the records that moves block back to flag. Block stops being final |
| Reports from readers, and sampling of allowed items | A new operation on the records that moves allow to flag. Allow stops being final |
| The context around an item, for the reviewer | Where the review item is built, by the item's context id |
| Assigning items to reviewers, locks and priorities | The review queue |
| A reviewer's screen, sign-in and roles | A layer over `pending_reviews` and `review` |
| An HTTP service | A layer over the pipeline |
| A timer that calls `retry_held`, and a wait between an item's retries | A scheduler outside the project, and `retry_held` |
| Batches, rate limits and backoff | Inside a classifier |
| Scoring again after a policy change | A job over the store |
| A loader for a public labelled dataset | The evaluation's input |
| Reviewers' verdicts used as labels | The evaluation's input, read from the audit log |
| Counts and alerts (held items, reviews that overturn a flag) | Readers of the audit log |
| How long text is kept, and erasing it | The store's item table. Audit entries hold no text |
| Another database, and more than one writer | Another store, checked by the contract tests |

## At scale: what breaks first, and where the fix attaches

The store is one SQLite file with one writer at a time. Its write lock is held only
for the write of a claim, a verdict or a review, and no classifier call runs inside it.
A held item is scored again only when someone runs `retry-held`. Each row below is a
break that comes with growth, in the order it comes, and the fix in this design.

| What breaks | What grows | The sign | The fix | Where it attaches |
|---|---|---|---|---|
| Calls over the provider's rate limit fail | Classifier calls per second from every process on one key, retries included | Entries with the failure `http_429`. Items stay held and use no retry | A rate limit and backoff inside the classifier | A new implementation of `Classifier` that wraps `OpenAIModerationClassifier` |
| Held items outgrow `retry-held` run by hand | Items per second, times the length of a classifier outage | Held items wait longer for a verdict, and each `retry-held --limit` run returns as many entries as its limit. While the outage lasts, each run appends one more hold entry to every item it takes, and takes the same oldest items again. No count of held items is built | A timer that calls `retry_held`, one run at a time: two runs at once take the same oldest items, and the later run's appends are refused after its classifier calls. A count of held items | A scheduler outside the project that calls `ModerationPipeline.retry_held`. The count is a reader of the audit log |
| A `retry-held` run takes items whose first classifier call is still running | Submissions in flight while `retry-held` runs | Two classifier calls for one item. The `submit` whose append is refused returns the retry run's entry | A claim that says when it was made, and a `retry_held` that leaves out claims younger than the classifier's time limit | `ModerationPipeline.retry_held` and `ModerationStore.list_by_verdict`, a change to both |
| Writes wait for one another | Writes per second, summed over every process: two per new item, one per retry and per review | `StoreBusy` from `submit`, `retry-held` or `review` after the store's 30-second wait. A `submit` refused at its second write leaves the item held | A store with more than one writer at a time | A new implementation of `ModerationStore`, checked by the store's contract tests, made in `command_line.py` in place of `SqliteModerationStore` |
| Flagged items arrive faster than reviewers decide them | Items per second, times the share flagged | The oldest `flagged_at` in `queue` falls further behind | The policy owner sets each `flag_at` from `evaluate` on a labelled sample of the application's own text, within what the reviewers can read, and a `block_at` where a block with no human look is acceptable | The policy and the labelled set: new files, no code |
| Reviewers decide the same items | Reviewers working the queue at the same time | Every reviewer's `queue` lists the same oldest items, and `review` refuses with `ReviewNotPending` an item another reviewer decided first | Assigning items to reviewers. The queue stays a query over the flagged items | The review queue: `ModerationRecords.pending_reviews` and `ModerationStore.list_by_verdict`, a change to both |
| Text in another language is scored wrongly | Languages | No error. The normaliser deletes a joiner some scripts use inside words, and one policy scores every language. It shows in `evaluate` on a labelled sample in that language, and in the share of flags reviewers allow | A normaliser, a policy and a labelled set per language, and a classifier where the model does not cover it. `retry_held` scores every held item with its pipeline's policy, so each language has its own pipeline and store | The `normalise` argument of `ModerationPipeline`, the policy, the labelled set and the classifier: new implementations of swap points. `TextItem` has no language, so the choice of pipeline is a change in `command_line.py` or the application |
| The file keeps every text | Items stored, over time | The file grows with each item's text, and nothing removes one | A job that erases old text from the item table, keeping a hash of it: `submit_once` compares the text as written, and would refuse a later submission of the same item with `ConflictingItem`. Audit entries hold no text and stay as they are | The store's item table: a new store method, since `ModerationStore` has no erase, and a job that calls it |

The first break is the provider's rate limit: submissions do not wait for one
another's classifier calls. The fixes that change code around the swap points, rather
than being a new implementation of one, are the timer for held items, the age of a
claim in `retry_held`, assigning items to reviewers, the choice of pipeline by language
and the job that erases text.

## Areas

- Pipeline: the modules, the types, the functions and the rules the tests check.
  `docs/spec/pipeline.md`.
- Thresholds and evaluation: who sets the thresholds, how the two kinds of error are
  weighed, the example policy and the evaluation command.
  `docs/spec/thresholds-and-evaluation.md`.
