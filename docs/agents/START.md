# Starting your own moderation project from this template

Follow these steps once, in order, in a repo that was started from
`text-moderation-template`. The last step deletes this file. In the template's own
repo, skip this file.

Change no code until step 3 is agreed. Ask the questions a few at a time and wait for
the answers.

## 1. Ask about the use

- What text is moderated, who writes it and who reads it.
- The project's name, as it is written in a title, and whether the repo is public or
  private.
- Whether the text is shown before the verdict arrives, as in a live chat, or only
  after it, as with a comment that waits to be published. What the application does
  with text that is flagged or held follows from this, and it is the application's
  choice: the project returns a verdict and delivers nothing.
- Which languages the text is in.
- Whether the text may be sent to a hosted provider, and which classifier is wanted:
  OpenAI's Moderation API, Google's `documents:moderateText`, or a model of the
  person's own.
- Who the policy owner is: the one person who answers for what the application lets
  through.
- Which categories matter for this text, and in which of them a block with no human
  look is acceptable.
- Whether a labelled sample of the person's own text exists, and who would label one.
- Who reviews flagged text, how many reviewers there are, and what they work in: the
  command line, or a screen of their own.
- How much text arrives, whether more than one process will submit it, and where the
  project runs.
- How the application calls the project: as a Python library, or over HTTP.
- What must happen beyond a verdict: penalties for an author, appeals, reports from
  readers.
- How long text may be kept.
- How a change reaches `main` and whether `ai-code-review` reviews each change, as
  `docs/agents/REVIEW.md` describes.

## 2. Run the project as it is

Follow "Set up" in `README.md`. Ask the person to fill in `.env`. Do not ask for a key
in the conversation. Then, with the commands in "Commands":

1. Submit a harmless text and show the verdict.
2. Submit the text of an item labelled harmful in `evaluation/labelled_items.jsonl`,
   under an id of its own, and show the verdict and its reasons.
3. If an item was flagged, show `queue`, record a `review` for it, and show its
   `history`.
4. Run `evaluate`, and show how many of the labelled items the example policy allows,
   flags and blocks.

This shows the person what they start from: the four verdicts, the review queue, the
audit log, and an example policy whose thresholds are not calibrated.

## 3. Agree what changes

Compare the answers with what is built. `docs/SPEC.md` lists what is built and, under
"Not built, and where each attaches", what is left out. The table below covers the
common cases.

| The answer | What it needs |
|---|---|
| English text, OpenAI's classifier, one process, reviewers on the command line, called as a Python library | Nothing new. Only the policy file, the labelled set and `.env` change |
| Google's classifier, or a model of the person's own | A new implementation of `Classifier`, and a policy written for its categories |
| Languages other than English | The normaliser and the classifier, with a policy per language |
| Text longer than the classifier takes | A classifier that wraps another and splits the text |
| Text shown before the verdict arrives | Nothing in the project. The application removes the text when the verdict is flag or block |
| More than one process that submits, or another database | A new implementation of `ModerationStore`, checked by the contract tests in `tests/moderation_store_contract.py` |
| The application is not in Python | An HTTP service over the pipeline |
| A screen for reviewers, or sign-in and roles | A layer over `pending_reviews` and `review` |
| Penalties, appeals, or reports from readers | The matching rows of the "Not built" table |
| Held items scored again on a timer | A scheduler outside the project that calls `retry-held` |
| A limit on how long text is kept | A job over the store's item table |

Show the person the list of what their answers need, in the order you would build it,
and say what stays as it is. Wait for the person to agree to the list. The parts are
put together in `text_moderation/command_line.py`.

## 4. Make the repo the person's own

- `README.md`: replace the title and the opening with the project's own name and use.
  Remove "Make it your own" and "Status". Keep the sections on the setup and the
  commands.
- `AGENTS.md`: under the first line, add the line "Started from
  [text-moderation-template](https://github.com/abhydesai/text-moderation-template),
  version" followed by the version in the template's `CHANGELOG.md`. Write the answers
  on the way of working under "Before the merge" and "Commits and pushes".
- `.github/workflows/review-pull-requests.yaml`: if `ai-code-review` reviews each
  change, ask the person to add the two secrets `docs/agents/REVIEW.md` names to the
  repo. If it does not, delete the file and `.ai-code-review.toml`.
- `docs/SPEC.md`: rewrite "What the app does" for this project. Keep the rest, and
  update it in each change that alters how the project works.
- `docs/DECISIONS.md`: keep it. Its entries say why the project works as it does. Add
  an entry for each choice made in step 3, with what was turned down.
- `CHANGELOG.md`: replace its entries with one line that names the template version the
  project started from.
- `pyproject.toml`: set `name`, `description` and `version`.
- The policy: copy `policy.example.toml` to a policy file of the project's own, with
  the owner's name and a version of its own, and point `MODERATION_POLICY` at it. Its
  thresholds stay the example's until the owner sets them from a labelled sample, as
  `docs/spec/thresholds-and-evaluation.md` describes.
- `evaluation/`: when the person has a labelled sample of their own text, replace
  `labelled_items.jsonl` with it and run `score-labelled-set`, which replaces
  `saved_scores.jsonl`. Two tests read the committed files, one in
  `tests/test_evaluate_thresholds.py` and one in `tests/test_command_line.py`: change
  what they expect in the same change. Until then keep both files.
- `LICENSE`: keep the template's MIT text, which asks to stay with a copy of the
  template. If the person names a license for their own work, add it beside it.

## 5. Plan the first change and delete this file

If step 3 named anything to build, create the file for the first piece of work in
`docs/work/`, as `docs/work/README.md` describes. Then delete this file, its row in the
files table of `README.md` and the "Starting your own moderation project" section of
`AGENTS.md`.

Run `npm run check`, then ask the person to commit and push. Wait until the `check` job
has passed on GitHub.
