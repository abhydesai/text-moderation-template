# Tech stack

The main technology choices for this repo: one line per choice, saying what it is and why
it was chosen, for example the language and framework of the frontend and of the backend,
the database, and where the app is hosted. The dependency files list every package, so
this file lists only the choices a change should not go against. The test, lint and format
tools are in `docs/agents/CHECKS.md`.

Update it in the same change that adds or replaces a choice.

## Choices

- Python 3.12, as a library with a command line. The project has no server and no
  frontend.
- OpenAI's Moderation API as the example classifier, with the dated model
  `omni-moderation-2024-09-26`. It is free to use and takes an API key.
- The OpenAI SDK for Python as the client. It is the client a production caller of the
  API uses.
- SQLite through the standard library's `sqlite3` for the store: transactions and a
  unique item id, with no server to run.
- TOML through the standard library's `tomllib` for the policy file. A person who is not
  an engineer can read it, and a quoted key holds a category name such as
  `harassment/threatening`.
- `dataclasses` and `typing.Protocol` for the types and the interfaces. No validation
  library.
- `argparse` for the command line.
- `uv` to run the commands and the tests. It is the Python tool in
  `docs/agents/CHECKS.md`.
- pytest, `ruff` and `ty` for the checks, as `docs/agents/CHECKS.md` gives for a Python
  backend. This repo has no frontend, so it sets up only that half.
- `npm run check` to run the checks, with `lefthook` for the pre-commit hook, as
  `docs/agents/CHECKS.md` names them. Node.js is needed for the checks only.
