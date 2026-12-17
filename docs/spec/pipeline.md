# Pipeline

The modules, the types, the functions and the rules the tests check. `docs/SPEC.md` has
the overview and the path of one item.

## Modules

The package is `text_moderation`.

| Module | What it holds |
|---|---|
| `moderation_types.py` | The data types, the two interfaces and the errors |
| `normalise_text.py` | `normalise_text` |
| `threshold_policy.py` | `load_policy` and `decide` |
| `openai_moderation_classifier.py` | The classifier that calls OpenAI's Moderation API, and the function that builds its SDK client |
| `sqlite_moderation_store.py` | The store in one SQLite file |
| `utc_clock.py` | `utc_now`, the clock used when none is passed in |
| `moderation_pipeline.py` | `ModerationPipeline`: `submit` and `retry_held` |
| `moderation_records.py` | `ModerationRecords`: the review queue, a review and a history |
| `evaluate_thresholds.py` | The evaluation of a policy on the labelled set |
| `command_line.py` | The command line, and the one place the parts are put together |

`policy.example.toml` is the example policy. `evaluation/` holds the labelled set and
its saved scores. A scripted classifier for the tests lives under `tests/`.

## Types

```python
class Verdict(StrEnum):    # ALLOW, FLAG, BLOCK, HOLD
class Basis(StrEnum):      # CLAIM, SCORES, CLASSIFIER_FAILURE, PROVIDER_FAILURE,
                           # CLASSIFIER_NOT_SET_UP, REVIEW

@dataclass(frozen=True)
class TextItem:
    item_id: str
    text: str
    author_id: str         # opaque, never interpreted
    context_id: str        # the conversation or page the text belongs to; opaque

@dataclass(frozen=True)
class Scores:
    by_category: Mapping[str, float]
    model_reported: str    # the model name in the provider's response

@dataclass(frozen=True)
class CategoryThresholds:
    flag_at: float | None
    block_at: float | None

@dataclass(frozen=True)
class Policy:
    version: str
    owner: str
    classifier: str
    model: str             # the model the classifier is asked for
    retries: int
    thresholds: Mapping[str, CategoryThresholds]

@dataclass(frozen=True)
class Reason:
    category: str
    score: float
    threshold: float       # the threshold that was reached

@dataclass(frozen=True)
class AuditEntry:
    item_id: str
    at: datetime                         # timezone-aware, UTC
    verdict: Verdict
    basis: Basis
    reasons: tuple[Reason, ...]
    scores: Mapping[str, float] | None
    classifier: str | None
    model_asked: str | None
    model_reported: str | None
    policy_version: str
    failure: str | None                  # a failure code, never a message
    reviewer_id: str | None
    note: str | None

@dataclass(frozen=True)
class StoredItem:
    item: TextItem
    received_at: datetime
    latest: AuditEntry
    entry_count: int

@dataclass(frozen=True)
class ReviewItem:
    item_id: str
    author_id: str
    context_id: str
    text: str                            # as written
    received_at: datetime
    flagged_at: datetime
    scores: Mapping[str, float] | None   # None for an unscored item
    reasons: tuple[Reason, ...]
    classifier: str
    model_asked: str
    policy_version: str
    failure: str | None                  # set for an unscored item
    attempts: int

class ClassifierError(Exception)         # carries reason: str, a failure code
class ClassifierNotSetUp(ClassifierError)
class InvalidItem(Exception)
class InvalidPolicy(Exception)
class InvalidReview(Exception)
class PolicyMismatch(Exception)
class ConflictingItem(Exception)
class ReviewNotPending(Exception)
class StoreBusy(Exception)
```

What an audit entry holds, by its basis:

| Field | `SCORES` | `CLASSIFIER_FAILURE` | `PROVIDER_FAILURE` and `CLASSIFIER_NOT_SET_UP` | `REVIEW` |
|---|---|---|---|---|
| `verdict` | allow, flag or block | hold or flag | hold | allow or block |
| `reasons` | the categories that reached the verdict's threshold, ordered by category; empty for allow | empty | empty | empty |
| `scores` | every score | `None` | `None` | `None` |
| `classifier`, `model_asked` | set | set | set | `None` |
| `model_reported` | set | `None` | `None` | `None` |
| `policy_version` | the active policy's | the active policy's | the active policy's | copied from the flag entry it resolves |
| `failure` | `None` | a failure code | a failure code | `None` |
| `reviewer_id` | `None` | `None` | `None` | set |
| `note` | `None` | `None` | `None` | the reviewer's note, or `None` |

An entry with the basis `CLAIM` is the first entry of every item the pipeline claims,
written before the item is scored. An item stored before the claim was built has
none. It has the fields of the `PROVIDER_FAILURE` column,
except that `failure` is `None` and `at` is the item's `received_at`.

An entry with verdict `FLAG` and basis `CLASSIFIER_FAILURE` is an unscored item: it used
its retries and waits for a reviewer.

`attempts` is the number of an item's entries with the basis `SCORES` or
`CLASSIFIER_FAILURE`. An entry with the basis `CLAIM` or `PROVIDER_FAILURE` is not an
attempt.

The failure codes are a closed set: `timeout`, `unreachable`, `http_<status>`,
`malformed_response`, `missing_key`, `category_mismatch`, `invalid_score` and
`unexpected_<ExceptionClassName>`. An exception's message is never stored.

The verdicts an item can move between:

| From | To | By |
|---|---|---|
| new | allow, flag, block, hold | `submit` |
| hold | allow, flag, block, hold | `retry_held` |
| flag | allow, block | `review` |

Allow and block are final.

## Interfaces

The classifier and the store are interfaces. The normaliser and the clock are functions
passed in.

```python
class Classifier(Protocol):
    name: str
    model: str  # the model asked for
    categories: frozenset[str]  # the provider's names, unchanged

    def score(self, text: str) -> Scores: ...  # raises ClassifierError


class ModerationStore(Protocol):
    # raises ConflictingItem, StoreBusy
    def submit_once(
        self, item: TextItem, received_at: datetime, first_entry: AuditEntry
    ) -> tuple[StoredItem, bool]: ...  # the item, and whether this call stored it
    def find_item(self, item_id: str) -> StoredItem | None: ...
    # raises StoreBusy
    def append_entry(self, entry: AuditEntry, expected_entries: int) -> bool: ...
    def list_by_verdict(self, verdict: Verdict, limit: int) -> list[StoredItem]: ...
    def entries_for(self, item_id: str) -> list[AuditEntry]: ...
```

`score` raises `ClassifierNotSetUp` when the provider refuses the caller, for example a
wrong key. That failure is not the item's, and no retry helps with it.

What a store must hold:

- `submit_once` looks the id up and writes in one transaction. For a new id it writes
  the item and `first_entry` together and returns the item with `True`. For a known id
  with the same content it writes nothing and returns the stored item with `False`.
  For a known id with different content it raises `ConflictingItem`. Of two calls
  with one new id at the same moment, one stores the item and the other gets it back
  with `False`.
- No method of a store calls the classifier or waits for one.
- The same content means the same `text` as written, the same `author_id` and the same
  `context_id`. Nothing is normalised for the comparison.
- `append_entry` appends only if the item has exactly `expected_entries` entries.
  Otherwise it returns `False` and writes nothing. The check, the new entry and the
  item's latest verdict are one transaction.
- The store gives each entry a sequence number. `entries_for` returns entries in that
  order, and an item's latest entry is the one with the highest number. The time in
  `at` is not used for order.
- `list_by_verdict` returns the oldest `limit` items with that latest verdict, ordered
  by `received_at`, then `item_id`.
- No entry is changed or deleted.

The SQLite store:

- Two tables: the items, each with its latest verdict and its entry count, and the
  audit entries, with triggers that refuse an update, a delete or a replacement.
- One store object holds one connection. Two callers at the same moment use two store
  objects on the same file.
- `submit_once` and `append_entry` start with `BEGIN IMMEDIATE`.
- A time is stored as text in UTC, so that the order of the text is the order of the
  times. A time with no timezone raises `ValueError` and nothing is written.
- `close` closes the connection. Only the thread that made a store object can use it or
  close it.
- The write lock is held only for the lookup and the write of one call. A second
  writer waits up to 30 seconds and then gets `StoreBusy`. `wait_seconds` sets the
  wait, and a test shortens it.

## Functions

```python
def normalise_text(text: str) -> str
def load_policy(path: Path) -> Policy                    # raises InvalidPolicy
def decide(
    scores: Mapping[str, float], policy: Policy
) -> tuple[Verdict, tuple[Reason, ...]]
def utc_now() -> datetime

def build_openai_client(
    api_key: str, http_client: httpx2.Client | None = None
) -> OpenAI
class OpenAIModerationClassifier:                        # a Classifier
    def __init__(self, model: str, make_client: Callable[[], OpenAI]) -> None
    def score(self, text: str) -> Scores

class SqliteModerationStore:                             # a ModerationStore
    def __init__(self, database_path: str, wait_seconds: float = 30.0) -> None
    def close(self) -> None

class ModerationPipeline:
    def __init__(
        self,
        classifier: Classifier,
        policy: Policy,
        store: ModerationStore,
        normalise: Callable[[str], str] = normalise_text,
        now: Callable[[], datetime] = utc_now,
    ) -> None                                            # raises PolicyMismatch
    def submit(self, item: TextItem) -> AuditEntry
        # raises InvalidItem, ConflictingItem, StoreBusy
    def retry_held(self, limit: int) -> list[AuditEntry]
        # raises ClassifierNotSetUp, StoreBusy

class ModerationRecords:
    def __init__(
        self, store: ModerationStore, now: Callable[[], datetime] = utc_now
    ) -> None
    def pending_reviews(self, limit: int) -> list[ReviewItem]
    def review(
        self, item_id: str, reviewer_id: str, verdict: Verdict,
        note: str | None = None,
    ) -> AuditEntry                    # raises InvalidReview, ReviewNotPending, StoreBusy
    def history(self, item_id: str) -> list[AuditEntry]

def run(
    argv: Sequence[str], environ: Mapping[str, str], stdin: TextIO, stdout: TextIO,
    classifier: Classifier | None = None,
) -> int
```

`ModerationRecords` needs no classifier, no policy and no key, so a reviewer can work
while the classifier is down.

### Submit

1. An empty `item_id`, `author_id` or `context_id` raises `InvalidItem` before the store
   is touched.
2. The text is normalised. For an id the store does not hold, text that is empty
   after normalising raises `InvalidItem` before anything is written. The id is
   looked up with `find_item`, which takes no lock. A known id goes on to step 3
   whatever its text, so other text for it is a conflict.
3. The id is claimed with `submit_once`: the first entry is hold with the basis
   `CLAIM`, and `received_at` and the entry's `at` are the time before the store is
   called. A known id returns its current entry and nothing else happens, so a second
   submission while the first is being scored gets the claim's hold.
4. For a new id the classifier scores the normalised text, with no lock of the store
   held. Valid scores go to `decide`, and the entry has the basis `SCORES`. A failure
   gives the entry described under "A classifier failure". The entry's `at` is the
   time after the classifier answered.
5. The entry is appended with `append_entry` and 1 expected entry, and returned. If
   the append is refused, a `retry_held` run took the claim first, and the item's
   current entry is returned.

A claim whose verdict is never appended, because the process ended during the call or
the append raised `StoreBusy`, stays held. `retry_held` scores it like any held item.
No lease and no recovery worker is built, so a `retry_held` run can take a claim whose
first call is still running, at the cost of one classifier call.

A caller that got hold or flag learns the later verdict by reading the item's history
by its id: `ModerationRecords.history` returns its entries, and the last one is the
current entry. Submitting the same item again also returns its current entry.

### A classifier failure

A failure is any exception from `score`, scores whose categories are not exactly the
policy's (`category_mismatch`), or a score that is not a finite number from 0 to 1
(`invalid_score`).

- `ClassifierNotSetUp`: in `submit`, the entry is hold with the basis
  `CLASSIFIER_NOT_SET_UP`. In `retry_held`, nothing is appended for the item and the
  exception is raised, which ends the run. Such entries never count as a retry, and
  neither does a claim.
- A classifier gives the codes `timeout`, `unreachable`, `http_<status>`,
  `malformed_response`, `missing_key`, `category_mismatch` and `invalid_score`. A
  `ClassifierError` with any other `reason` is stored as `unexpected_<its class name>`,
  so that a reason which quotes the text is not kept.
- A failure of the provider: the codes `timeout`, `unreachable`, `http_429` and
  `http_5xx` for any 5xx status. It is not a fault of the item. In `submit` and in
  `retry_held` the entry is hold with the basis `PROVIDER_FAILURE`, and it never
  counts as a retry. An item stays held for as long as such failures last, with no
  limit.
- Any other failure: count the item's entries with the basis `CLASSIFIER_FAILURE`,
  including the one about to be written. If the count is at most `policy.retries`, the
  item has a retry left and the entry is hold. Otherwise the entry is flag. Both have
  the basis `CLASSIFIER_FAILURE`.

With 2 retries and failures that are the item's own: the first failure is hold, the
first failed retry is hold, the second failed retry is flag. With 0 retries the first
such failure is flag.

### Retry

`retry_held(limit)` takes the oldest `limit` held items. For each it normalises and
scores the text with the active policy and normaliser, whatever policy the item was
first submitted under, and appends one entry with `append_entry` and the item's
`entry_count`. An append that is refused, because another run got there first, is left
out of the result. A `limit` below 1 raises `ValueError`. The text was accepted at
submit, so a retry does not check again that it is not empty after normalising.

### Review

`pending_reviews(limit)` takes the oldest `limit` items whose latest verdict is flag and
builds a `ReviewItem` from each item and its latest entry, the flag. `flagged_at` is
that entry's `at`, and the scores, the reasons, the classifier, the model, the policy
version and the failure are that entry's. A `limit` below 1 raises `ValueError`, and so
does a flag entry that names no classifier or model, which no pipeline writes.

`review` checks the verdict and the reviewer id before it reads the store. It then
appends one entry with the basis `REVIEW`, with `append_entry` and the item's
`entry_count`. The entry's `at` is the time after the item was found. An item that is
unknown, or whose latest verdict is not flag, raises `ReviewNotPending`, and so does an
append that is refused because another review got there first.

`history` returns the item's entries in the store's order, and an empty list for an
unknown item.

### The normaliser

In this order:

1. Delete each character whose Unicode category is `Cc` or `Cf` and for which
   `str.isspace()` is false. This removes zero-width characters.
2. Apply Unicode NFKC.
3. Replace each run of characters for which `str.isspace()` is true with one space.
4. Strip the ends.

It does not change case and does not map look-alike characters, because both change the
text the classifier was trained on. It is written for English: step 1 removes a joiner
that some scripts use inside words.

### The decision

A score at or above a category's `block_at` gives block. If none does, a score at or
above a category's `flag_at` gives flag. If none does, allow. A threshold that is not
set is never reached. `reasons` holds the categories that reached the threshold of the
verdict only: for a block, the categories at or above their `block_at`.

### The policy file

TOML. The top-level keys are `version`, `owner`, `classifier`, `model`, `retries` and
`thresholds`. Each category has a table `[thresholds."<category>"]` with an optional
`flag_at` and an optional `block_at`. A table with neither means the category is ignored
on purpose.

`load_policy` raises `InvalidPolicy` for: a file it cannot read, for example a path
with no file; a file that is not valid TOML; a missing top-level key; a key or a table
key it does not know; a `version`, `owner`, `classifier` or `model` that is not text; an
empty `version` or `owner`; `retries` that is not a whole number of 0 or more, or is a
boolean; `thresholds` or a category that is not a table; a threshold that is a boolean,
not a number, not finite or outside 0 to 1; a `flag_at` above its `block_at`.

Whether the policy's categories are exactly the classifier's is checked when the
pipeline is built, not when the file is loaded.

### The OpenAI classifier

- It is built on the OpenAI SDK for Python and calls the SDK's moderation method with
  the model the policy names and one text.
- `build_openai_client` makes the SDK client with retries off and a time limit of 10
  seconds. Retries are the pipeline's, through `retry_held`. The SDK's own defaults
  would retry and wait far longer before the item gets a verdict. The SDK applies
  the limit to connecting, to sending and to each wait for data, not to the call as a
  whole, so one call can take longer than 10 seconds. A limit on the whole call is not
  built.
- An empty key raises `ClassifierNotSetUp` with the code `missing_key`, so the item is
  held and uses no retry.
- The SDK reads `OPENAI_BASE_URL` from the environment and follows a redirect, so the
  process's own settings decide where a text is sent. `build_openai_client` does not
  check them.
- The classifier makes its client on the first call to `score`, so building a classifier
  needs no key.
- `name` is `"openai-moderation"`. `categories` is the thirteen names of the API's
  response: harassment, harassment/threatening, hate, hate/threatening, illicit,
  illicit/violent, self-harm, self-harm/intent, self-harm/instructions, sexual,
  sexual/minors, violence, violence/graphic.
- It reads the one result's `category_scores` under the API's names, with the slash and
  the hyphen, not under the SDK's Python attribute names: it asks the SDK for the raw
  response and reads its JSON. It reads the response's `model` into
  `Scores.model_reported`. It returns the scores as the response names them, and the
  pipeline compares the names with the policy's.
- It does not use `flagged`, `categories` or `category_applied_input_types`: those are
  the provider's policy, and the thresholds are the owner's.
- HTTP 401 or 403 raises `ClassifierNotSetUp`. A timeout, a connection error, another
  error status, or a response it cannot read as exactly one result with scores and a
  model raises `ClassifierError` with the code `timeout`, `unreachable`,
  `http_<status>` or `malformed_response`. The error holds neither the key nor the
  text, and has no link to the SDK's own error, whose message can quote both.
- `httpx2` is the HTTP library of the SDK version in `uv.lock`. A test passes
  `build_openai_client` an `httpx2.Client` whose transport answers from a script.

### The model names

The policy's `model` is compared with `Classifier.model`, the model asked for, when the
pipeline is built, and with the model asked for in the saved scores. The model the
response reports is recorded in the entry and compared with nothing.

### The command line

`text-moderation`, with these commands. Each prints JSON. `run` is the entry point; a
test passes it a scripted classifier.

| Command | What it does | Needs |
|---|---|---|
| `submit --id --author --context` | Reads the text from standard input and prints the verdict | The policy, the database, the key |
| `retry-held --limit` | Scores held items again | The policy, the database, the key |
| `queue --limit` | Lists the items waiting for review | The database |
| `review <id> --reviewer --verdict --note` | Records a reviewer's allow or block | The database |
| `history <id>` | Prints an item's audit entries | The database |
| `evaluate` | Evaluates the policy on the labelled set from the saved scores | The policy |
| `score-labelled-set` | Scores the labelled set against the real API and saves the scores. Run by hand | The policy, the key |

The environment gives `OPENAI_API_KEY`, `MODERATION_POLICY` (a path) and
`MODERATION_DATABASE` (a path). `.env.example` names them. The command line reads the
environment it is given and does not read a `.env` file itself.

It is run as `uv run python -m text_moderation.command_line <command>`.

- `submit`, `review` and each item of `retry-held` and `history` print an audit entry
  as an object with the entry's fields. `queue` prints a list of review items. A time
  is ISO 8601 text.
- A command returns 0. `submit` returns 0 for a hold too: the hold is the verdict.
- A refusal returns 1 and prints `{"error": "<the error's class>", "message": "..."}`.
  The refusals are `InvalidItem`, `ConflictingItem`, `InvalidReview`,
  `ReviewNotPending`, `StoreBusy`, `InvalidPolicy`, `PolicyMismatch`,
  `ClassifierNotSetUp` from `retry-held`, `InvalidEvaluation` from `evaluate` and
  `score-labelled-set`, and `MissingSetting` for a variable the command needs that is
  not set.
- `evaluate` and `score-labelled-set` do not open the database and do not need
  `MODERATION_DATABASE`. `docs/spec/thresholds-and-evaluation.md` gives their options,
  what they print and what they refuse.
- A wrong argument, among them a `--limit` below 1, ends the command with the argument
  parser's own message and the status 2.
- With no `OPENAI_API_KEY`, `submit` holds the item with the failure `missing_key`.
  The key is checked when an item is scored, so `retry-held` is refused with
  `ClassifierNotSetUp` when an item is held, and prints an empty list when none is.

## Rules

Each rule is one or more tests. The pipeline's tests use the scripted classifier. A test
of two callers at the same moment uses two store objects on one temporary file.

1. Submitting the same item twice returns the same entry, calls the classifier once and
   leaves the claim and one more audit entry. After a review, submitting it again returns the review's
   entry.
2. Two calls of `submit_once` with one new id at the same moment give one stored item
   with one entry: one call stores it, and the other gets it back as not new.
3. A known id with a different text, author or context raises `ConflictingItem`, writes
   nothing and does not call the classifier.
4. `normalise_text` removes zero-width and control characters, applies NFKC, leaves one
   space for each run of whitespace, and gives the same result when applied twice to
   each case in its test.
5. The classifier receives the normalised text. The store and the review item hold the
   text as written.
6. An empty id, author or context, or text that is empty after normalising, raises
   `InvalidItem`. Nothing is stored and the classifier is not called.
7. `decide`: a score equal to a threshold reaches it; block wins over flag; a threshold
   that is not set is never reached; below every threshold gives allow.
8. `reasons` holds exactly the categories that reached the threshold of the verdict,
   ordered by category, each with its score and that threshold. With one category above
   its block threshold and another above its flag threshold only, it holds the first.
9. A classifier failure never gives allow, block or a flag with scores. Its entry holds
   a failure code from the closed set, and an exception whose message quotes the text
   leaves no part of the message in the entry.
10. Scores whose categories differ from the policy's give the code `category_mismatch`,
    and a score that is not a finite number from 0 to 1 gives `invalid_score`.
11. `load_policy` raises `InvalidPolicy` for each case listed under "The policy file",
    among them a misspelt `flag_at`.
12. Building the pipeline raises `PolicyMismatch` when the policy's classifier name,
    model or set of categories differs from the classifier's.
13. `retry_held` touches only held items, the oldest `limit` of them. A retry that
    succeeds moves the item to the verdict its scores give.
14. With a policy of 2 retries, an item that fails at submit and at both retries, each
    time with a failure of its own, has the entries hold, hold, flag, the last with the
    basis `CLASSIFIER_FAILURE`, and is in the review queue with no scores and 3
    attempts. With 0 retries, a failure of the item's own at submit gives that flag at
    once.
15. A `ClassifierNotSetUp` at submit gives hold with the basis `CLASSIFIER_NOT_SET_UP`.
    In `retry_held` it appends nothing and is raised. Neither uses a retry.
16. Two `retry_held` runs at the same moment, both failing, append one entry for an
    item, not two.
17. `pending_reviews` returns the oldest `limit` items whose latest verdict is flag, and
    no other item.
18. `review` raises `InvalidReview` for a verdict other than allow or block or an empty
    reviewer id, and `ReviewNotPending` for an item that is unknown, not flagged or
    already reviewed. Of two reviews of one item at the same moment, one succeeds.
19. `queue`, `review` and `history` work with no key and no policy file.
20. A first submission writes the claim and then appends one entry. Every retry that
    is not refused and every review appends exactly one entry. An item's current
    verdict is the last entry of its history, also when two entries have the same time.
21. The SQLite store refuses an update, a delete or a replacement of an audit entry.
22. `submit_once` on a known id and `append_entry` with the wrong count change nothing.
    A failure between the entry's insert and the update of the latest verdict leaves
    neither. A writer that waits past the limit gets `StoreBusy`. These run as contract
    tests against any store, except the failure between the two writes and the wait
    past the limit, which are tests of the SQLite store.
23. Every entry has a UTC time, a policy version and the fields its basis gives in the
    table under "Types".
24. The key and the item's text appear in no field the pipeline writes to an audit
    entry and in no `ClassifierError`. A reviewer's note is stored as written.
25. The OpenAI classifier, with the SDK given a transport that answers from a script in
    the API's JSON: the client has retries off and the 10-second limit; it sends the
    model and the one text; it returns `Scores` under the API's thirteen names; it
    ignores `flagged`; it raises `ClassifierNotSetUp` for 401 and 403 and
    `ClassifierError` for
    a timeout, a 500 and a malformed response.
26. `policy.example.toml` loads, and names the classifier `openai-moderation`, the
    model `omni-moderation-2024-09-26` and exactly the classifier's thirteen categories.
27. The evaluation's counts are right on a set built in the test. `load_saved_scores`
    refuses each case listed in `docs/spec/thresholds-and-evaluation.md`, and
    `score-labelled-set` sends the classifier the normalised text.
28. The tests open no network connection: a fixture makes any connection, and any
    lookup of a host name, fail the test.
29. A failure of the provider (`timeout`, `unreachable`, `http_429` or a 5xx status)
    gives hold with the basis `PROVIDER_FAILURE`, in `submit` also with 0 retries. An
    item that meets such failures more often than the policy has retries stays held.
    Between an item's own failures they are not counted, so the item is flagged only
    after its own failures have used its retries, and its `attempts` leave them out.
    After such a failure a `retry_held` run goes on to the next item.
30. While a classifier call of `submit` runs, a second submission of the same id
    returns hold with the basis `CLAIM` and calls no classifier, and a review of
    another item and a read of the history return. One id gets one classifier call.
31. A claim whose verdict was never appended stays held with the one entry, and
    `retry_held` scores it.
32. A submission whose claim a `retry_held` run scored first appends nothing and
    returns that run's entry. A submission whose verdict meets `StoreBusy` raises it
    and leaves the claim, which `retry_held` scores.
33. A known id with text that is empty after normalising raises `ConflictingItem`.

## Checked by hand against the real API

The documentation read did not settle these. They were checked once with a real key on
2026-12-05, with the model `omni-moderation-2024-09-26`.

| Question | Answer |
|---|---|
| Whether the response's `model` is the name asked for or another name | The name asked for |
| The category names in the response, against the thirteen above | The same thirteen names |
| What an error response looks like | A JSON object with `message`, `type`, `code` and `param`. A model that does not exist gives the status 404 and the code `model_not_found` |
| The status for a wrong key | 401, with the code `invalid_api_key`. The message quotes the first and last characters of the key |
| Whether there is a limit on the length of a text | None was found: a request with a text of 2,080,000 characters returned scores. Whether the whole text was read is not known, and a limit is not published as of the check |
| Whether the dated model has a date of withdrawal | Not published as of the check. The API's entry for the model gives no shutdown date |

Through the command line, a wrong key gave a hold with the failure `http_401` from
`submit`, and the refusal `ClassifierNotSetUp` from `retry-held`. On a fresh clone,
the steps of `README.md` alone took one text from `submit` to the verdict allow, with
scores from the model.
