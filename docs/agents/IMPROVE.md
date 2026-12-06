# Improve

Run this after the review fixes and before the merge.

1. Look at what went wrong on this change: the review's findings, what the person
   corrected and what the checks caught.
2. Compare each mistake with the log at the end of this file.
   - If it is not in the log, add it as one line.
   - If it is in the log, it has happened twice. Add the correction to `AGENTS.md`, or
     suggest a change to `docs/agents/STANDARDS.md` for the person to make. The review
     reads `STANDARDS.md` and does not read `AGENTS.md`. If a tool can catch it, add it to
     the checks instead. Then remove its line from the log.
3. Remove any instruction that is out of date. Don't remove or weaken a check; ask first,
   as `docs/agents/CHECKS.md` says.
4. Improve this file, so that the next round makes a better change. Keep this as the last
   step.

## Mistakes seen once

Add one line per mistake at the end: the date and what went wrong.

- 2026-12-05: a Python block in a spec file failed `ruff format --check`, which also
  reads Markdown. A repeat adds to `AGENTS.md`: run `npm run format` after writing a
  Python block in a document.
- 2026-12-05: a sentence in a document said more than the code does: the spec's "a JSON
  object with the three keys" where other keys are accepted, and the README's "never
  allowed" for text a reviewer can allow. A repeat adds to `AGENTS.md`: read each
  sentence that states behaviour against the function it describes before the push.
