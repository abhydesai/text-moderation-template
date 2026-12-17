# Agent instructions

Started from [agent-repo-template](https://github.com/abhydesai/agent-repo-template),
version 2026-12-04.7.

## Starting your own moderation project

If `docs/agents/START.md` exists and this repo is not the template's own, the project
has not been made the person's own yet. Follow that file before any other work. Its
last step deletes it and this section.

## Before a change

- Read `docs/SPEC.md`, and open only the area files it links to that the change needs.
- Use the stack in `docs/TECH_STACK.md`. Ask before adding a framework or replacing a
  choice.
- Before proposing a new approach or feature, search `docs/DECISIONS.md` for an earlier
  decision on it.
- When planning new work, read `docs/PROPOSED.md` for proposals the work covers.
- If the work needs a spec or will take more than one session, create its file in
  `docs/work/` as described in `docs/work/README.md`.
- If `npm run check`, the hooks or the CI workflow do not exist yet, set them up as
  described in `docs/agents/CHECKS.md`.

## During a change

- Follow the coding standards in `docs/agents/STANDARDS.md`.
- Keep the work's file in `docs/work/` current.
- When the user decides for or against something, add an entry to `docs/DECISIONS.md`.
- When something is proposed and put off, add an entry to `docs/PROPOSED.md`.
- Update `docs/SPEC.md` in the same change that alters how the app works, and
  `docs/TECH_STACK.md` in the same change that adds or replaces a choice.

## Before the merge

- Run `npm run check`. Fix what the checks find, without weakening any rule. If a rule
  doesn't suit this project, ask first.
- Review the change as described in `docs/agents/REVIEW.md` and fix the findings.
- Follow `docs/agents/IMPROVE.md`.
- Update `CHANGELOG.md` when the change is one a user of the project would notice.
- Close the work's file in `docs/work/`: move what lasts into `docs/SPEC.md` and
  `docs/DECISIONS.md`, then delete it.
- A change reaches `main` through a pull request, which the user merges. A pull request
  stays under 700 changed lines, added and removed together, so a stage of the build
  may take more than one.

## Commits and pushes

- Leave commits and pushes to the user, unless the user explicitly asks for one in a
  specific case.

## Releases

- A version is named by its date, as in `2026-12-04`. A second version on the same day
  adds a number, as in `2026-12-04.1`.
- A version is cut in its own pull request: the version becomes a heading in
  `CHANGELOG.md` above the entries it holds, and `pyproject.toml` and `uv.lock` take
  the version in the form a Python package can hold, `2026.12.4` for `2026-12-04`.
- The tag has the version's name, is annotated, and goes on the merge commit of that
  pull request.
