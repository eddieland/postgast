# AGENTS.md

Instructions for any agent that works in this repository.

postgast is a published Python library that parses, deparses, normalizes, fingerprints, splits, and scans PostgreSQL
SQL. It binds to [libpg_query](https://github.com/pganalyze/libpg_query) through `ctypes`. It uses no Cython, Rust, or C
extensions. Keep it that way: `docs/architecture.rst` gives the reasons.

## Commands

```sh
git submodule update --init  # First: vendor/libpg_query is a submodule, and the build needs it.
make install                 # uv sync --all-groups
make build-native            # Compile libpg_query into src/postgast/. `make test` runs it when the library is missing.
make lint                    # Format and fix files in place, then check types (pyrefly).
make test                    # All tests except the fuzz tests.
make fuzz                    # The Hypothesis tests. CI runs them too.
make docs                    # HTML documentation. A warning fails the build.
make build                   # The wheel and the sdist.

uv run pytest tests/postgast/test_split.py                    # One file.
uv run pytest tests/postgast/test_split.py -k two_statements  # One test.
```

Always use `uv run`. Never use bare `pip install` or manual venv activation.

## How to work

- Work on a branch and open a pull request. Never push to `main`. One concern per pull request, kept small.
- Pull requests are squash-merged. The title, or the subject of a single commit, becomes the commit on `main`. Give both
  the same words. Write words that a person can read, with a conventional commit prefix.
- Before you open one, run `make lint` and `make test`. Say in it what changed, how you checked it, and what you could
  not check.
- Open it as a draft. A fresh reviewer reads the diff. This is an agent that did not write it. Settle its findings
  before the merge. Leave merging to Eddie unless he says otherwise.
- Record in the repository what a future session needs (a decision, a trap, a measurement). Nothing else is kept.
- Write the design for a larger change in the GitHub issue before you write the code. A larger change adds a feature or
  changes public behavior. State the problem, the approach, and the decisions that a reviewer can question. Put
  prototype results in the same issue. A small fix needs no design text.
- Link the issue from the pull request. Describe the behavior change in the pull request body and in `CHANGELOG.md`.
- This project keeps no specification files. The tests and the docstrings describe the behavior.
- Keep the feature matrix in `README.md` current. Add a row when a main library feature ships. Main library features
  include parse, deparse, normalize, and split. Do not add rows for small helpers.

## Traps

- Do not edit generated files by hand. They are `src/postgast/nodes/__init__.py`,
  `src/postgast/nodes/_generated.py`, `src/postgast/keywords.py`, and
  `src/postgast/pg_query_pb2.pyi` with `pg_query.desc`. Their generators are `make generate-nodes`,
  `make generate-keywords`, and `make proto`. `src/postgast/nodes/base.py` and `src/postgast/pg_query_pb2.py` are
  hand-written.
- `make generate-nodes` and `make check-nodes` fail with protobuf 7, which `uv.lock` pins (`FieldDescriptor.label` is
  gone). This command works: `uv run --no-project --with 'protobuf<7' python scripts/generate_nodes.py`.
- `[tool.cibuildwheel]` in `pyproject.toml` has its own `test-requires` list, separate from the `test` dependency group.
  Add every new test dependency to **both** lists: `[dependency-groups] test` and `test-requires` under
  `[tool.cibuildwheel]`. Otherwise the publish workflow wheel tests fail with `ModuleNotFoundError`.
- A new function of libpg_query needs a line in `pg_query_exports.def`. Windows exports only the functions in that file.
- When you upgrade `vendor/libpg_query`, compare `src/postgast/precedence.py` with the precedence block of `gram.y`.
- `make lint` runs codespell with `--write-changes`, so it can change a correct word. Read the diff. Add such a word to
  `ignore-words-list` in `pyproject.toml`.
- brash changes a comment directly above a constant to a `#:` doc comment. A note on why the code is so keeps a plain
  `#` and a blank line below it. brash needs Python 3.12 or later. `make lint` fails in an environment
  with an older Python. In that case, run `UV_PYTHON=3.12 make install`.

## Conventions

`make lint` enforces the format, the docstrings, and the types. It does not check these conventions:

- The line length is 120 characters for all files. The code supports Python 3.10 or later.
- New modules: plain names (`split.py`), not underscore-prefixed.
- The `__init__.py` re-exports and `__all__` define the public API. Module prefixes do not.
- `uv add <pkg>` adds a core dependency. Keep the core list small: it is `protobuf` today.
- `uv add --dev <pkg>` adds a dev dependency. `uv add --group recipes <pkg>` and `uv add --group docs <pkg>` add to the
  recipes group and the docs group.
- Create a script in `scripts/` sparingly. Add one only for a repeated workflow that does not fit a `make` target or a
  one-liner. Keep one script to one job. A script that grows large belongs in the library or in a `Makefile` target.
- Start every script with a [uv script header](https://docs.astral.sh/uv/guides/scripts/#declaring-script-dependencies)
  (`# /// script` block) that declares `requires-python` and any `dependencies`. Use **Typer** for CLI argument parsing
  and **Rich** for terminal output.

## Documentation Style

This style applies to every piece of prose the project produces. That includes documentation, docstrings, issues, commit
messages, PR titles and bodies, and review comments. It does not apply to code, identifiers, or quoted tool output.

The rules follow the principles of ASD-STE100 (Simplified Technical English), applied informally. They are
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
  or names another version than the tag. Never create, move, or delete a `v*` tag by hand.
- After a release, the top section has a date. The next pull request with a change that a user can see adds a new
  `## X.Y.Z (unreleased)` section above it, with the next patch version. Never add an entry to the section of a released
  version. CI fails if the newest release still says `unreleased`, or if its section has an entry that the tag does not
  have.
