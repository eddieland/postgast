### Requirement: CI workflow splits lint and test into separate jobs

The CI workflow (`.github/workflows/ci.yml`) SHALL define two top-level jobs: `lint` and `test`. The `test` job SHALL
depend on `lint` (via `needs: lint`) so that test matrix jobs only run after linting passes.

#### Scenario: Lint failure blocks tests

- **WHEN** the `lint` job fails (e.g., ruff finds a formatting issue)
- **THEN** no `test` matrix jobs SHALL start

#### Scenario: Lint passes, tests run

- **WHEN** the `lint` job succeeds
- **THEN** all `test` matrix jobs SHALL start in parallel

### Requirement: Lint job runs on Linux with a single Python version

The `lint` job SHALL run on `ubuntu-latest` with a single Python version. It SHALL execute all formatting, spelling,
linting, and type-checking steps: mdformat, codespell, ruff check, ruff format, and basedpyright.

#### Scenario: Lint job executes all checks

- **WHEN** the `lint` job runs
- **THEN** it SHALL execute mdformat, codespell, ruff check, ruff format --check, and basedpyright in sequence

#### Scenario: Lint job does not run tests

- **WHEN** the `lint` job runs
- **THEN** it SHALL NOT execute pytest or any test commands

### Requirement: Test job runs across OS and Python version matrix

The `test` job SHALL use a strategy matrix with:

- OS: `ubuntu-latest`, `macos-latest`, `windows-latest`
- Python: `3.10`, `3.11`, `3.12`, `3.13`, `3.14`

Each matrix combination SHALL run as a separate job using `runs-on: ${{ matrix.os }}`.

#### Scenario: Full matrix expansion

- **WHEN** the CI workflow triggers
- **THEN** the `test` job SHALL produce 15 matrix jobs (3 OSes × 5 Python versions)

#### Scenario: Matrix job uses correct runner

- **WHEN** a matrix job has `os: macos-latest` and `python-version: 3.12`
- **THEN** it SHALL run on a macOS runner with Python 3.12 installed

### Requirement: Test job builds native library with platform-appropriate method

The `test` job SHALL build the libpg_query native library before running tests. On Linux and macOS, it SHALL use
`make build-native`. On Windows, it SHALL use a different build method (e.g., `nmake /F Makefile.msvc` or
`uv build --wheel`) since the project Makefile does not support Windows.

#### Scenario: Linux/macOS native build

- **WHEN** a test matrix job runs on `ubuntu-latest` or `macos-latest`
- **THEN** it SHALL execute `make build-native` to compile and copy the shared library

#### Scenario: Windows native build

- **WHEN** a test matrix job runs on `windows-latest`
- **THEN** it SHALL NOT call `make build-native`
- **THEN** it SHALL use an alternative build method appropriate for Windows

### Requirement: Test job runs pytest on all matrix entries

Every `test` matrix job SHALL execute `uv run pytest` to run the test suite. Tests SHALL NOT include integration tests
(which require Docker/PostgreSQL).

#### Scenario: Tests execute on each platform

- **WHEN** a test matrix job completes the native library build
- **THEN** it SHALL run `uv run pytest` and report results

### Requirement: Coverage uploads from a single matrix entry

The CI workflow SHALL upload coverage data to Codecov from exactly one matrix entry: `ubuntu-latest` with Python `3.14`.
All other matrix entries SHALL skip the coverage upload step.

#### Scenario: Coverage upload on designated entry

- **WHEN** the test matrix job for `ubuntu-latest` + Python `3.14` completes
- **THEN** it SHALL run pytest with `--cov --cov-report=xml` and upload `coverage.xml` to Codecov

#### Scenario: Coverage skipped on other entries

- **WHEN** a test matrix job runs on any OS/Python combination other than `ubuntu-latest` + `3.14`
- **THEN** it SHALL NOT upload coverage data to Codecov

### Requirement: Workflow triggers on push and PR to main branches

The CI workflow SHALL trigger on `push` to `main` and `master` branches, and on `pull_request` targeting `main` and
`master` branches. This matches the existing trigger configuration.

#### Scenario: PR triggers CI

- **WHEN** a pull request is opened targeting the `main` branch
- **THEN** both the `lint` and `test` jobs SHALL run

#### Scenario: Push triggers CI

- **WHEN** a commit is pushed to the `main` branch
- **THEN** both the `lint` and `test` jobs SHALL run

### Requirement: Submodules are checked out for native library build

All jobs that build the native library SHALL checkout the repository with `submodules: true` and `fetch-depth: 0` to
ensure the `vendor/libpg_query` submodule is available and git-tag-based versioning works.

#### Scenario: Submodule available in test job

- **WHEN** a `test` matrix job starts
- **THEN** the `vendor/libpg_query/` directory SHALL exist and contain the libpg_query source code

### Requirement: Protobuf version compatibility job

The CI workflow SHALL include a job that runs the test suite against both ends of the declared protobuf range: the exact
floor named in `pyproject.toml` `dependencies`, and the latest published protobuf release. Neither version SHALL be
written literally into the workflow. Both SHALL be resolved from the dependency declaration at run time, so that the job
tracks `pyproject.toml` automatically and a floor which no longer imports fails CI.

Each leg SHALL move only the protobuf version, resolving every other dependency exactly as the `test` job does, so that
a red leg always names protobuf rather than an unrelated dependency's floor. Lowering the whole environment
(`--resolution lowest-direct` applied to every direct dependency) SHALL NOT be used: it makes a failure ambiguous, and
it forces invented lower bounds on unrelated packages purely to keep the resolution installable.

The floor leg SHALL resolve the protobuf specifier read from `pyproject.toml` downward, landing on the lowest
*installable* version in the declared range. The latest leg SHALL take the newest published release. Both legs SHALL
print the resolved protobuf version before running the suite, so a failure names the version that produced it, and SHALL
run the suite without re-resolving the version they just pinned.

The latest leg is deliberately unpinned and is therefore not reproducible across time: a newly published protobuf
release may turn it red with no change to the repository. That is the intended signal (an early warning that a protobuf
release broke postgast), and it SHALL NOT be suppressed by pinning the version. It SHALL NOT be marked
`continue-on-error`, since a silent canary defeats the purpose.

#### Scenario: Floor is exercised

- **WHEN** the compatibility job runs its floor leg
- **THEN** it resolves the exact minimum protobuf version permitted by `dependencies`, prints it, and the test suite
  passes

#### Scenario: Latest release is exercised

- **WHEN** the compatibility job runs its latest leg
- **THEN** it resolves the newest published protobuf release compatible with the job's Python version, prints it, and
  the test suite passes

#### Scenario: Neither version is hardcoded

- **WHEN** the protobuf floor in `pyproject.toml` `dependencies` is changed
- **THEN** the compatibility job exercises the new floor without any edit to the workflow file

#### Scenario: Only protobuf is moved

- **WHEN** either leg resolves its protobuf version
- **THEN** every other dependency stays at the version the `test` job resolves, so no unrelated package needs a lower
  bound declared solely to keep this job installable

#### Scenario: Mismatched floor fails CI

- **WHEN** the declared floor is lower than the protobuf version required to import `pg_query_pb2`
- **THEN** the floor leg fails

#### Scenario: A breaking protobuf release fails CI

- **WHEN** a newly published protobuf release cannot load the committed descriptor set
- **THEN** the latest leg fails rather than being skipped or downgraded to a warning

#### Scenario: Job runs on a single OS

- **WHEN** the compatibility job is scheduled
- **THEN** it runs on Linux only, since protobuf runtime compatibility is not platform-dependent
