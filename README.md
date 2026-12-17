# Text moderation template

A small project to start from when text that people write has to be moderated before
others read it: a chat message, a comment, an article. A caller submits the text and
gets a verdict back: allow, flag for a human reviewer, block, or hold because the
classifier failed.

The project normalises the text, gets a score per category from a hosted moderation
model, and compares the scores with the thresholds in a policy file. Flagged text waits
in a review queue. Every verdict, retry and review is written to an audit log.

It is a template, not a finished product. It builds the least that makes the system
work, puts each part that differs between uses behind a swap point, and lists what it
leaves out and where each would attach.

## What it does

- **Four verdicts.** A caller submits a text and gets allow, flag, block or hold.
- **Scores from a hosted model.** The text is normalised and scored per category by
  OpenAI's Moderation API. The project trains no classifier.
- **A policy file.** The thresholds per category are in one file, checked at start
  against the classifier's model and categories.
- **Each item once.** An item is submitted by its id. The same id again returns its
  verdict without scoring it, and the same id with other text is refused.
- **Hold and retry.** When the classifier fails, the item is held and scored again
  later. After the last retry it is flagged as unscored. A failure of the provider as
  a whole, such as a timeout, uses no retry.
- **A review queue.** Flagged items wait for a person, who allows or blocks each one.
- **An audit log** of every verdict, retry and review, which is only added to.
- **An evaluation** of a policy on a labelled set, from saved scores.

It has no HTTP service and no reviewer screen, and it moderates English only. The full
list of what is left out is in the
["Not built" table of `docs/SPEC.md`](docs/SPEC.md#not-built-and-where-each-attaches).

## Set up

The project needs [uv](https://docs.astral.sh/uv/), which installs Python 3.12 and the
dependencies, and a key for OpenAI's API. The Moderation API is free to use.

```sh
uv sync
cp .env.example .env
```

Fill in `.env`:

| Variable | What to put |
|---|---|
| `OPENAI_API_KEY` | The key |
| `MODERATION_POLICY` | `policy.example.toml` |
| `MODERATION_DATABASE` | A path for the SQLite file, such as `moderation.db`. It is created when missing |

The command line reads the environment and does not read `.env` itself, so load the
file into the shell:

```sh
set -a && . ./.env && set +a
```

Then submit a text:

```sh
echo "good game everyone" | uv run python -m text_moderation.command_line \
  submit --id message-1 --author author-1 --context chat-1
```

It prints the audit entry of the verdict as JSON. With no key the verdict is hold, with
the failure `missing_key`.

## Commands

Each is run as `uv run python -m text_moderation.command_line <command>` and prints
JSON. A command returns 0, or 1 for a refusal, which is printed as
`{"error": ..., "message": ...}`. A wrong argument ends the command with the status 2
and the argument parser's message, which is not JSON.

| Command | What it does | Needs |
|---|---|---|
| `submit --id <id> --author <id> --context <id>` | Reads the text from standard input and prints its verdict | The policy, the database, the key |
| `retry-held --limit <n>` | Scores up to `n` held items again | The policy, the database, the key |
| `queue --limit <n>` | Lists up to `n` items waiting for a review, oldest first | The database |
| `review <id> --reviewer <id> --verdict allow\|block [--note <text>]` | Records a reviewer's verdict on a flagged item | The database |
| `history <id>` | Prints an item's audit entries | The database |
| `evaluate [--category <name> --thresholds 0.3,0.5,0.7]` | Counts the policy's errors on the labelled set from the saved scores, or one category's errors at each listed threshold | The policy |
| `score-labelled-set` | Scores the labelled set with the classifier and saves the scores to `evaluation/saved_scores.jsonl` | The policy, the key |

`evaluate` and `score-labelled-set` take `--labelled` and `--scores` for other paths
than the two files in `evaluation/`. "The command line" in `docs/spec/pipeline.md` and
"The evaluation command" in `docs/spec/thresholds-and-evaluation.md` give what each
command prints and refuses.

To change the project, also install Node.js and
[gitleaks](https://github.com/gitleaks/gitleaks), run `uv run lefthook install` for the
pre-commit hook, and run `npm run check` before a commit.

## How it works

![A text item passes the normaliser, the classifier and the policy, and its verdict is stored with an audit entry](docs/images/architecture.svg)

The project is a Python library with a small command line. The classifier returns a
score between 0 and 1 for each of its categories. A policy file, owned by a named
person, holds an optional flag threshold and an optional block threshold per category.
A score at or above a block threshold blocks the text; otherwise a score at or above a
flag threshold sends it to a reviewer; otherwise it is allowed.

When the classifier fails, the text is held and scored again later. After the retries
the policy gives, it goes to a reviewer without scores. A timeout, a failed connection,
a rate limit and a 5xx status use no retry, so an outage of the provider sends no item
to a reviewer. Text that could not be scored is never allowed without a reviewer's
verdict.

An evaluation command counts, on a labelled set, the harmful text a policy's thresholds
miss and the harmless text they catch.

Each part is described in `docs/SPEC.md`.

## Swap points

A swap point is a part with one built choice that someone starting from the template is
likely to replace.

| Swap point | What is built |
|---|---|
| The classifier | OpenAI's Moderation API, model `omni-moderation-2024-09-26` |
| The policy | An example policy for OpenAI's categories, not calibrated |
| The normaliser | One function, written for English |
| The store | One SQLite file |
| The labelled set | About 100 made-up items, with harmful examples in five categories, and their saved scores |

Google's `documents:moderateText` is the named alternative for the classifier. What the
template leaves out, such as that classifier, appeals and an HTTP service, is listed
with where each would attach in the
["Not built" table of `docs/SPEC.md`](docs/SPEC.md#not-built-and-where-each-attaches).

## At scale

The store is one SQLite file, and the classifier is called while its write lock is held,
so one item is submitted at a time. The first break comes once submissions from more
than one process overlap: each waits for the call before it, and after 30 seconds is
refused with `StoreBusy`. The breaks that follow, as items, reviewers and languages
grow, are listed in order with their fix and where it attaches in
["At scale" in `docs/SPEC.md`](docs/SPEC.md#at-scale-what-breaks-first-and-where-the-fix-attaches).

## Make it your own

1. Create a new repo from this one, under your project's own name.
2. Open a coding agent in the repo and say what text you need to moderate.

The agent then follows `docs/agents/START.md`. It takes these steps, which you can also
take by hand:

1. It asks about the use: the text and who reads it, whether the text is shown before
   the verdict arrives, the classifier, the policy owner, the reviewers, and how the
   application calls the project.
2. It runs the project as it is, with the example policy and the labelled set.
3. It compares your answers with what is built, and lists which parts your use needs
   replaced or added. You agree the list before any code changes. For some uses the
   list is empty and only the policy file and the labelled set change.
4. It makes the repo yours: the name, the README, the spec's overview, the changelog
   and your own policy file.
5. It plans the first piece of work, if there is one.

## Files

| File | What it holds |
|---|---|
| `AGENTS.md` | How to work in this repo |
| `docs/agents/START.md` | The steps an agent follows once to make the project your own |
| `docs/SPEC.md` | How the system works, what is built and what is not |
| `docs/spec/pipeline.md` | The Python modules, the types, the functions and the rules the tests check |
| `docs/spec/thresholds-and-evaluation.md` | Who sets the thresholds, the example policy and the evaluation command |
| `docs/DECISIONS.md` | What was chosen and what was turned down |
| `docs/TECH_STACK.md` | The main technology choices |
| `docs/work/call-the-classifier-outside-the-write-lock.md` | The work in progress: an id is claimed first, and the classifier is called with no lock held |
| `text_moderation/` | The library and the command line. "Modules" in `docs/spec/pipeline.md` lists each module |
| `tests/` | The tests, with the scripted classifier and the tests of the store's contract |
| `policy.example.toml` | The example policy |
| `evaluation/labelled_items.jsonl`, `evaluation/saved_scores.jsonl` | The labelled set, and the scores the example policy's model gave it |
| `package.json`, `pyproject.toml`, `lefthook.yml`, `.gitleaks.toml`, `.gitleaks.working-folder.toml` | The checks and the pre-commit hook |
| `.github/workflows/ci.yaml` | The `check` job, which runs `npm run check` on every push |
| `.ai-code-review.toml` | The settings of the review run by hand, as `docs/agents/REVIEW.md` describes |
| `.claude/settings.json` | The hooks for Claude Code: the checks at the end of a turn, and no edits to `.env` |
| `.env.example` | The names of what the command line reads from the environment |
| `CHANGELOG.md` | What changed in each version |
| `LICENSE` | The MIT license |
