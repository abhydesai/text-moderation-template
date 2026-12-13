# Review

Run this when a change is complete and `npm run check` passes, before the merge. The
review is made by `ai-code-review` (https://github.com/abhydesai/ai-code-review), which
sends the change to several models and reports findings. Its `README.md` says how to set
it up.

When the work is large and built in stages, suggest to the person a review at the end of
each stage, and do not wait for the end of the work. Reviewers given too much to read at
once can make mistakes.

## Run the review

The review reads committed files only, so ask the person to commit the change first. A
review calls paid model APIs, so ask the person before each run.

Before the first run on a change, delete an `ai-code-review-findings.json` left from an
earlier change. The tool reads it as an earlier round of this change and counts its cost.

From the `ai-code-review` folder:

```
uv run ai-code-review run --checkout <this project's folder> --base main --pull-request <its number> --out <this project's folder>/ai-code-review-findings.json
uv run ai-code-review gate --checkout <this project's folder> --findings <this project's folder>/ai-code-review-findings.json
```

## What the review reports

`run` prints each finding with its file and line as one of three kinds. A `critical` must
be fixed. A `suggestion` and a `pre_existing` defect do not block the merge. `gate` prints
PASS or FAIL with the reasons.

## After the review

Fix every `critical`, run `npm run check` again, and run both commands again with the same
findings file, until `gate` prints PASS. If the review did not complete, or `gate` fails
on the round cap, stop and tell the person. Then follow `docs/agents/IMPROVE.md`.

The person may choose to merge without another round when every `critical` is fixed.
`gate` still prints FAIL in that case, so say in the pull request what was fixed and why
no further round was run.

When a `suggestion` is taken into the code, record it by its id from the findings file:

```
uv run ai-code-review taken --checkout <this project's folder> <finding id>...
```

Without records of the reviews, which the tool's `README.md` describes, the command says
so and records nothing.
