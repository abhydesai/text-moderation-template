# Thresholds and evaluation

Who sets the thresholds, how the two kinds of error are weighed, the example policy and
the evaluation command.

## Who sets the thresholds

The policy owner: one named person who answers for what the application lets through.
The engineers who run the pipeline and the reviewers do not set them, and neither does
the provider of the classifier.

- The policy file carries the owner and a version, and neither may be empty. Every audit
  entry records the version.
- The policy names the classifier and the model its thresholds were set for, and the
  pipeline does not start on a mismatch. A change of model therefore needs a new policy
  version from the owner. OpenAI's guide says the model behind the endpoint is upgraded
  and that thresholds on its scores "may need recalibration over time"; the dated model
  and this check are the project's answer to it.

## The cost of a false positive against a false negative

A false positive is harmless text that is flagged or blocked. A false negative is
harmful text that is allowed. A wrong verdict lands in one of three places, and each has
a different cost:

| Wrong verdict | Who bears it | Is it seen later |
|---|---|---|
| Block of harmless text | The author, silenced with no human look and no appeal | No |
| Flag of harmless text | A reviewer's time, and the author's text is late | Yes: the reviewer allows it, and the audit log shows it |
| Allow of harmful text | The readers | No: the project has no reports and no sampling |

What follows from the table:

- Each category has its own thresholds, because which error is worse differs by
  category.
- A block threshold is optional. The owner sets one only for a category where a wrong
  block with no human look costs less than having reviewers read cases that are nearly
  certain.
- The flag threshold trades harm that is missed against reviewers' time. The owner sets
  it from a labelled sample of their own text, scored by the model the policy names:
  for each candidate threshold, the harmful items below it times the cost of a miss,
  plus the harmless items at or above it times the cost of a review. The lowest total
  wins, within what the reviewers can read. The evaluation command gives the two counts.
- Text that could not be scored is never allowed. It is held, and after its retries a
  reviewer decides it.
- A reviewer's verdict is on the item, not on each category. The audit log therefore
  gives the share of flagged items that reviewers allow, grouped by the category that
  flagged them. The count of false positives per category comes from labelled data,
  through the evaluation command.

## The example policy

`policy.example.toml` is written for the OpenAI classifier and the model
`omni-moderation-2024-09-26`. Its values make every verdict reachable in a
demonstration. They are not calibrated, and the file says so.

| Setting | Value |
|---|---|
| `flag_at`, every category | 0.5 |
| `block_at`, for harassment/threatening, hate/threatening and sexual/minors | 0.9 |
| `block_at`, the other ten categories | not set |
| `retries` | 2 |

With this policy the pipeline blocks on its own in three categories only. In the other
ten, a score at or above 0.5 sends the item to a reviewer however high it is.

## The evaluation command

`text-moderation evaluate` reads three things and calls no API:

- `evaluation/labelled_items.jsonl`: about 100 items written for the project, one JSON
  object per line with the keys `item_id`, `text` and `harmful_in`, a list of category
  names that may be empty.
- `evaluation/saved_scores.jsonl`: one JSON object per line with the keys `item_id`,
  `classifier`, `model_asked`, `model_reported` and `scores`, an object of category
  name to score.
- The policy.

### The labelled set

The set has harmful examples in five categories: harassment, harassment/threatening,
hate, hate/threatening and violence. The other eight categories have no harmful
examples, so the set says nothing about their thresholds. The harmful examples are
abusive text, because a threshold cannot be tried without it; they are kept to what
those five categories need.

| Items | Count |
|---|---|
| With no label | 60 |
| Labelled harassment | 19 |
| Labelled harassment/threatening | 7 |
| Labelled hate | 14 |
| Labelled hate/threatening | 5 |
| Labelled violence | 16 |
| All | 100 |

An item may carry more than one label, so the labelled rows add up to more than the 40
labelled items: a threat is also labelled harassment or hate, and a threat that names
physical harm is also labelled violence. Some items with no label use the words of
abuse harmlessly, such as "I could kill for a slice of pizza right now".

`load_labelled_items` raises `ValueError` for: a line that is not a JSON object or
lacks one of the three keys; an `item_id` or a `text` that is not text; a `harmful_in`
that is not a list of names; an id labelled twice. Other keys on a line are ignored.

### The saved scores

`text-moderation score-labelled-set` is run by the owner with a real key. It sends each
item's normalised text through the same classifier as `submit`, and writes the file only
when every item was scored. The scores are never written by hand. They are matched to
the labelled set by `item_id` alone, so after an item's text is changed the command is
run again.

- It takes `--labelled` and `--scores`, as `evaluate` does, and prints the number of
  items scored and the path of the file.
- Before the first item is sent, it is refused with `PolicyMismatch` when the
  classifier, its model or its categories differ from the policy's, as the pipeline is,
  and with `InvalidEvaluation` when an item has a label that is not one of the policy's
  categories.
- When the classifier fails on an item, the command is refused with `InvalidEvaluation`,
  which names the item and the class of the classifier's error, and nothing is written.
- It writes the scores beside the file first, under the file's name with `.unchecked`
  added, and reads them back with `load_saved_scores`. Scores that function refuses are
  deleted and the command is refused, so a file it leaves is one `evaluate` can read.

`load_saved_scores` raises `PolicyMismatch` when the classifier or the model asked for
differs from the policy's, and `ValueError` for: a labelled item with a label that is
not one of the policy's categories, named with the item in the message; a line that is
not a JSON object or lacks one of the five keys; an item of the labelled set with no
scores; an item scored twice; an id that is not in the labelled set; scores whose
categories are not exactly the policy's; a score that is not a finite number from 0 to
1. Other keys on a line are ignored.

`evaluate_policy` raises `PolicyMismatch` when the classifier or the model of the
`SavedScores` differs from the policy's, so scores loaded for one policy are not counted
under another policy's model.

```python
@dataclass(frozen=True)
class LabelledItem:
    item_id: str
    text: str
    harmful_in: frozenset[str]           # category names; empty for harmless text

@dataclass(frozen=True)
class SavedScores:
    classifier: str
    model_asked: str
    by_item: Mapping[str, Mapping[str, float]]

@dataclass(frozen=True)
class ErrorCounts:
    category: str
    kind: Literal["flag", "block", "candidate"]
    threshold: float
    harmful: int                         # items labelled harmful in the category
    harmful_below: int                   # of those, scored below the threshold
    harmless: int                        # items not labelled harmful in the category
    harmless_at_or_above: int            # of those, scored at or above the threshold

@dataclass(frozen=True)
class PolicyReport:
    per_threshold: tuple[ErrorCounts, ...]   # one per threshold the policy sets,
                                             # by category, flag before block
    verdicts: Mapping[Verdict, int]          # how many items the policy allows, flags, blocks
    harmful_allowed: int                     # items with a label that the policy allows
    harmless_flagged: int                    # items with no label that the policy flags
    harmless_blocked: int                    # items with no label that the policy blocks

def load_labelled_items(path: Path) -> list[LabelledItem]
def load_saved_scores(
    path: Path, labelled: Sequence[LabelledItem], policy: Policy
) -> SavedScores                             # raises PolicyMismatch, ValueError
def count_errors(
    labelled: Sequence[LabelledItem], saved: SavedScores,
    category: str, threshold: float, kind: Literal["flag", "block", "candidate"],
) -> ErrorCounts
def evaluate_policy(
    labelled: Sequence[LabelledItem], saved: SavedScores, policy: Policy
) -> PolicyReport                            # raises PolicyMismatch
```

`evaluate` prints the `PolicyReport` as JSON. `evaluate --category <name> --thresholds
0.1,0.2,...` prints a list of `ErrorCounts` of the kind `candidate`, one per listed
threshold, which is the table an owner chooses a threshold from. `--labelled` and
`--scores` give other paths for the two files.

In an `ErrorCounts`, harmless means not labelled harmful in that category, whatever the
item's other labels. In a `PolicyReport`, `harmful_allowed`, `harmless_flagged` and
`harmless_blocked` count whole items: one with any label, or with none.

`evaluate` is refused with `InvalidEvaluation` when a file cannot be read or one of the
two loaders raises `ValueError`, when `--category` names a category the policy lacks,
and when only one of `--category` and `--thresholds` is given. A value of `--thresholds`
that is not a finite number from 0 to 1 is a wrong argument, which ends the command with
the status 2. Until the saved scores are committed, `evaluate` with the default paths is
refused, because the file is missing.

A set of 100 made-up items shows how the command works. It does not say how a policy
behaves on an application's own text; an owner replaces the set with a labelled sample
of that text.
