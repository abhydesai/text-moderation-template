# Changelog

What changed in each version of the template, for someone who started from an earlier
one. Add an entry when a change is one a user of the template would notice.

A version is named by its date and is a git tag of the same name. A second version on
the same day adds a number, as in `2026-12-04.1`.

## Unreleased

## 2026-12-17

- `submit` claims a new id in a short write and calls the classifier with no lock of
  the store held, so a slow classifier call no longer makes other submissions and
  reviews wait. The history of an item submitted from this version on starts with a
  hold entry of the new basis `claim`, and an item stored earlier has none. A second
  submission while the first is being scored gets that hold. A store written for the `ModerationStore` interface changes `submit_once`: it takes
  the first entry in place of the `evaluate` callback and returns the stored item
  with whether the call stored it.
- A failure of the provider (a timeout, no connection, `http_429` or a 5xx status)
  leaves an item held and uses none of its retries. Its audit entry has the new basis
  `provider_failure`, so a reader of the audit log that lists the bases needs the new
  value. A store written for the `ModerationStore` interface needs no change. The
  rule applies to entries written from this version on: a timeout stored earlier with
  the basis `classifier_failure` still counts as a retry.
- An "At scale" section in `docs/SPEC.md`, with a short one in the README: what
  breaks first as the pipeline grows, the sign of it, and where each fix attaches.
- A code of conduct, a contributing guide, a security policy, issue forms and a pull
  request template, from agent-repo-template 2026-12-06.1.
- `docs/SPEC.md` says that what an application does on flag and hold is the adopter's
  choice, and that a caller learns a later verdict from the item's history.

## 2026-12-05.1

- The review workflow, `.github/workflows/review-pull-requests.yaml`, is removed. A
  pull request is reviewed by hand before the merge, as `docs/agents/REVIEW.md`
  describes.

## 2026-12-05

The first version. It holds everything `docs/SPEC.md` describes:

- The data types, the classifier and store interfaces, and the errors, in
  `text_moderation/moderation_types.py`.
- The normaliser, `normalise_text`.
- The policy: `load_policy` and `decide` in `text_moderation/threshold_policy.py`, and
  the example policy `policy.example.toml`.
- The store in one SQLite file, `text_moderation/sqlite_moderation_store.py`, and the
  tests of the store's contract in `tests/moderation_store_contract.py`, which another
  store can be run against.
- `ModerationPipeline`, with `submit` and `retry_held`, in
  `text_moderation/moderation_pipeline.py`, and `utc_now` in
  `text_moderation/utc_clock.py`.
- `ModerationRecords`, with `pending_reviews`, `review` and `history`, in
  `text_moderation/moderation_records.py`.
- The classifier for OpenAI's Moderation API, `OpenAIModerationClassifier`, and
  `build_openai_client`, in `text_moderation/openai_moderation_classifier.py`. The
  OpenAI SDK is the project's first dependency.
- The command line, `text_moderation/command_line.py`, with the commands `submit`,
  `retry-held`, `queue`, `review` and `history`.
- The evaluation of a policy's thresholds, in `text_moderation/evaluate_thresholds.py`,
  the labelled set `evaluation/labelled_items.jsonl`, and the commands `evaluate` and
  `score-labelled-set`.
- The README has the setup and the commands, and `docs/agents/START.md` has the steps
  that make the project a person's own.
- The saved scores of the labelled set, `evaluation/saved_scores.jsonl`, so `evaluate`
  prints a report with no key.
- `load_policy` raises `InvalidPolicy` for a file it cannot read, so a wrong policy
  path is printed as a refusal.
