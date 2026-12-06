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

## Status

The build is in progress. The command line runs: "The command line" in
`docs/spec/pipeline.md` lists its commands and what each needs. `docs/SPEC.md` describes
what will be built and lists what is built so far, and `docs/work/build-the-template.md`
holds the build steps. This README gains the setup and the commands in the last build
step.

## How it works

![A text item passes the normaliser, the classifier and the policy, and its verdict is stored with an audit entry](docs/images/architecture.svg)

The project is a Python library with a small command line. The classifier returns a
score between 0 and 1 for each of its categories. A policy file, owned by a named
person, holds an optional flag threshold and an optional block threshold per category.
A score at or above a block threshold blocks the text; otherwise a score at or above a
flag threshold sends it to a reviewer; otherwise it is allowed.

When the classifier fails, the text is held and scored again later. After the retries
the policy gives, it goes to a reviewer without scores. Text that could not be scored is
never allowed.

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

## Files

| File | What it holds |
|---|---|
| `AGENTS.md` | How to work in this repo |
| `docs/SPEC.md` | How the system works, what is built and what is not |
| `docs/spec/pipeline.md` | The Python modules, the types, the functions and the rules the tests check |
| `docs/spec/thresholds-and-evaluation.md` | Who sets the thresholds, the example policy and the evaluation command |
| `docs/DECISIONS.md` | What was chosen and what was turned down |
| `docs/TECH_STACK.md` | The main technology choices |
| `docs/work/build-the-template.md` | The build steps |
| `package.json`, `pyproject.toml`, `lefthook.yml`, `.gitleaks.toml` | The checks and the pre-commit hook |
| `.github/workflows/ci.yaml` | The `check` job, which runs `npm run check` on every push |
| `.github/workflows/review-pull-requests.yaml`, `.ai-code-review.toml` | The review of each pull request by `ai-code-review`, and its settings |
| `.claude/settings.json` | The hooks for Claude Code: the checks at the end of a turn, and no edits to `.env` |
| `.env.example` | The names of what the command line reads from the environment |
| `CHANGELOG.md` | What changed in each version |
| `LICENSE` | The MIT license |
