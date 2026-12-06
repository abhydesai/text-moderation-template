# Build the template

Status: in progress

## What and why

Build what `docs/SPEC.md`, `docs/spec/pipeline.md` and
`docs/spec/thresholds-and-evaluation.md` describe. Nothing exists yet beyond the
documents and the architecture diagram.

## Spec

`docs/SPEC.md` and the two files in `docs/spec/`. The rule numbers below are the ones
in `docs/spec/pipeline.md`.

## Plan

Each step ends with `npm run check` passing. A pull request holds one step or more and
stays under 700 changed lines, with a review before its merge.

Three parts need a real key and are the owner's, marked "By the owner" below. A coding
agent builds and tests everything else, writes in "Notes for the next session" that the
part is waiting, and stops there. It never writes `evaluation/saved_scores.jsonl` or an
answer under "Checked by hand" itself.

Stage 1

- [x] 1. Checks, hooks and CI as `docs/agents/CHECKS.md` describes, for the Python half
      only, with the agent hooks for Claude Code. The frontend tools and Playwright
      are left out, in the commands and in CI, and `check:quick` runs the same as
      `check`. Proof: `npm run check` passes on a placeholder module and test, and the
      `check` job passes on GitHub. Then delete
      `docs/agents/START.md` and "Starting a new project" from `AGENTS.md`.

Stage 2

- [x] 2. `moderation_types.py` and `normalise_text.py`. Proof: rule 4.
- [x] 3. `threshold_policy.py` and `policy.example.toml`. Proof: rules 7, 8 and 11.
- [x] 4. `sqlite_moderation_store.py` and the contract tests. Proof: rules 2, 21 and
      22, the order of `list_by_verdict` and of `entries_for`, with `evaluate` given
      as a counting function.

Stage 3

- [x] 5. `ModerationPipeline.submit`, with the scripted classifier and the fixture
      that refuses a network connection. Proof: rules 1 (without the review), 3, 5
      (without the review item), 6, 9, 10, 12 and 28, what rules 14 and 15 say of a
      submission, and rules 20 and 23 for a submission.
- [x] 6. `retry_held`. Proof: rules 13 to 16 (rule 14 without the review queue), and
      rules 20 and 23 for a retry.
- [x] 7. `ModerationRecords`. Proof: rules 17 and 18, the rest of rules 1, 5 and 14,
      and rules 20 and 23 for a review.

Stage 4

- [x] 8. `openai_moderation_classifier.py`. Proof: rules 24, 25 and 26.
- [ ] 8a. By the owner, with a real key: answer each item under "Checked by hand
      against the real API" in `docs/spec/pipeline.md` and write the answers there.
- [x] 9. `command_line.py`. Proof: one test calls `run` with a scripted classifier and
      one temporary database file across calls, and takes four items through the
      commands: allow; flag then a review; block; hold then retries to an unscored
      flag then a review. It checks each history, and rule 19.

Stage 5

- [x] 10. `evaluate_thresholds.py`, the labelled set and the `score-labelled-set`
      command. Proof: rule 27.
- [ ] 10a. By the owner, with a real key: run `score-labelled-set` and commit the saved
      scores. Proof: `evaluate` prints a report from the committed files with no key
      set.
- [x] 11. The README: how to set it up, the commands, the swap points and the files.
      The architecture diagram is checked against what was built. Proof: a read of the
      README against the commands.
- [ ] 11a. By the owner, with a real key: on a fresh clone, the README's steps alone
      take one item from submit to a verdict.

## Open questions

None. What the documentation leaves open is listed under "Checked by hand against the
real API" in `docs/spec/pipeline.md`, and is answered in step 8a.

## Notes for the next session

Steps 1 to 11 are done. Steps 8a, 10a and 11a are waiting on the owner, with a real
key. For 10a, run `score-labelled-set` with `MODERATION_POLICY` set to
`policy.example.toml`, commit `evaluation/saved_scores.jsonl`, and check that
`evaluate` prints a report with no key set. Until then `evaluate` is refused, because
that file is missing. When 10a is done, take the sentence on the saved scores out of
"Status" in `README.md` and out of "What is built" in `docs/SPEC.md`. In step 11 the
README's steps were run on a fresh clone with no key, up to a hold with the failure
`missing_key`.
