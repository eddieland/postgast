# CLAUDE.md

## Project Overview

postgast is a BSD-licensed Python library that parses, deparses, normalizes, fingerprints, splits, and scans PostgreSQL
SQL. It binds to [libpg_query](https://github.com/pganalyze/libpg_query) via `ctypes`. It uses no Cython, Rust, or C
extensions. It deserializes results into protobuf Python objects.

## Commands

All `make` targets use `uv run` to execute within the project virtualenv.

```bash
make install       # uv sync --all-groups
make fmt           # rumdl, codespell, brash, ruff check --fix, ruff format
make lint          # fmt + pyrefly
make test          # pytest
make coverage      # pytest-cov + HTML report (htmlcov/)
make all           # install + lint + test
uv run pytest tests/test_foo.py::test_bar -v  # single test
```

## Architecture

- `src/postgast/`: package source (hatchling, `packages = ["src/postgast"]`)
- `tests/`: pytest test directory
- `uv` manages dependencies. `hatchling` builds the package. The version comes from git tags (`uv-dynamic-versioning`).
- `__init__.py`: re-exports that define the public API
- The package uses the official `protobuf` library.

## Conventions

- New modules: plain names (`split.py`), not underscore-prefixed.
- The `__init__.py` re-exports and `__all__` define the public API. Module prefixes do not.
- [brash](https://github.com/eddieland/brash) codemods hold the code to some conventions. `make fmt` applies them, and
  CI fails with the diff where one would still change a file. `[tool.brash]` in `pyproject.toml` configures them. brash
  needs Python 3.12 or later.
  - `final-constants` annotates every `UPPER_CASE` module constant with `typing.Final` (`TIMEOUT: Final = 30`).
  - `doc-comments` writes a comment directly above a constant as a `#:` doc comment. A note on why the code is so keeps
    a plain `#` and a blank line below it.
  - `general-params` widens a `list`, `dict`, or `set` parameter that a function only reads (`Iterable`, `Mapping`).
  - `empty-collections` annotates an empty `[]`, `{}`, or `set()` that a function fills.
- Ruff: line-length 120, Google-style docstrings. Type checker: pyrefly, strict preset (`[tool.pyrefly]`). Python 3.10+.
- Always use `uv run`. Never use bare `pip install` or manual venv activation.
- `uv add <pkg>` adds a core dependency. Keep the core list small.
- `uv add --dev <pkg>` adds a dev dependency. `uv add --group recipes <pkg>` and `uv add --group docs <pkg>` add to the
  recipes group and the docs group.
- `uv run --with <pkg> <cmd>` adds a package for a single invocation. It does not modify `pyproject.toml`.
- `uv run --only-group dev <cmd>` runs with one dependency group and excludes the core dependencies.
- `uv sync --upgrade --all-groups` upgrades all dependencies to the latest compatible versions.

## Documentation Style

This style applies to every piece of prose the project produces. That includes documentation, docstrings, issues, commit
messages, PR titles and bodies, and review comments. It does not apply to code, identifiers, or quoted tool output.

The rules below follow the principles of ASD-STE100 (Simplified Technical English), applied informally. The rules are
authoritative. Write for readers whose first language is not English. Fix prose that breaks a rule when you edit the
file that holds it.

**Do:**

- Write one idea per sentence. Keep each sentence under 20 words.
- Use active voice and present tense.
- Use the same term for the same concept every time.
- Use concrete nouns. Name the file, the function, the table, or the service.

**Do not:**

- Use a dash (em dash, en dash, or hyphen) as punctuation between clauses. Use a period, a comma, or parentheses
  instead. A hyphen inside a compound word is fine.
- Use idioms. Write the literal meaning. A non-native speaker may not recognize the idiom.
- Use phrasal verbs. Write "start" instead of "spin up" and "remove" instead of "tear down". Write "deploy" instead of
  "roll out" and "use" instead of "fall back on".
- Use evaluative adjectives such as robust, elegant, seamless, comprehensive, powerful, significant, critical, or clean.
- Use the patterns "not just X, but Y" and "it's not X, it's Y".
- Write a three-item list for rhythm. Every item must carry content.
- Open with filler such as "This ticket aims to", "In order to", or "As part of our ongoing effort". State the point
  first.

## Changelog

`CHANGELOG.md` lists the changes in each release. alembic-pg-autogen and postgast use the same format.

- Each released version has a section `## X.Y.Z (YYYY-MM-DD)`. The newest release is first.
- The top section is `## X.Y.Z (unreleased)`. `X.Y.Z` is the version of the next release.
- Add an entry to the top section for each change that a user of the package can see. Put the entry under `### Added`,
  `### Changed`, `### Fixed`, or `### Removed`. End the entry with a link to the issue or pull request.
- Start the entry for a change that can break existing code with `**Breaking:**`.
- Raise the version in the top heading when a change needs a larger release. Before 1.0, a new feature or a breaking
  change raises the minor version. A fix raises the patch version.
- Do not edit the sections of released versions. The exception is a fix to a mistake.
- A release starts with a pull request that writes the release date (UTC) in place of `unreleased`. After it merges, run
  the Tag workflow (`.github/workflows/tag.yml`). The workflow stops and creates no tag if the top heading has no date,
  or names another version than the tag.
- After a release, the top section has a date. The next pull request with a change that a user can see adds a new
  `## X.Y.Z (unreleased)` section above it, with the next patch version. Never add an entry to the section of a released
  version. CI fails if the newest release still says `unreleased`, or if its section has an entry that the tag does not
  have.

## Scripts

**`scripts/`** holds standalone helper scripts for common DevOps tasks that any developer on the project may need.
Examples are code generation, release preparation, and data migration. Create scripts sparingly. Add one only for a
repeated workflow that does not fit a `make` target or a one-liner.

**Conventions:**

- Start every script with a [uv script header](https://docs.astral.sh/uv/guides/scripts/#declaring-script-dependencies)
  (`# /// script` block) that declares `requires-python` and any `dependencies`. Anyone can then run the script with
  `uv run scripts/foo.py` without installing extras into the project.
- Use **Typer** for CLI argument parsing. Typer generates `--help` with little extra code.
- Use **Rich** for terminal output such as tables, progress bars, and coloured status messages.
- Keep scripts focused: one script, one job. A script that grows large belongs in the library or in a Makefile target.

## cibuildwheel Test Dependencies

`[tool.cibuildwheel]` in `pyproject.toml` has its own `test-requires` list, separate from the `test` dependency group.
Add every new test dependency to **both** lists: `[dependency-groups] test` and `test-requires` under
`[tool.cibuildwheel]`. Otherwise the publish workflow wheel tests fail with `ModuleNotFoundError`.

## README Feature Matrix

Keep the feature matrix in `README.md` current. Add a row when a main library feature ships. Main library features
include parse, deparse, normalize, and split. Do not add rows for small helpers.

## Design Before Code

This project keeps no specification files. The tests and the docstrings describe the behavior.

Write the design for a larger change in the GitHub issue before you write the code. A larger change adds a feature or
changes public behavior. State the problem, the approach, and the decisions that a reviewer can question. Put prototype
results in the same issue. A small fix needs no design text.

Link the issue from the pull request. Describe the behavior change in the pull request body and in `CHANGELOG.md`.
