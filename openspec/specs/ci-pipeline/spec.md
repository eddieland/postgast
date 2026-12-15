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

The CI workflow SHALL include a job that runs the test suite against both ends of the declared protobuf range. One end
is the floor in `pyproject.toml` `dependencies`. The other end is the newest published protobuf release. The workflow
SHALL NOT contain either version as a literal. The job SHALL read both versions from the dependency declaration at run
time. The job then follows `pyproject.toml` with no workflow edit, and CI fails when the floor no longer imports.

Each leg SHALL change only the protobuf version. It SHALL resolve every other dependency the same way as the `test` job.
A failed leg then always points to protobuf, not to the floor of another dependency. The job SHALL NOT apply
`--resolution lowest-direct` to every direct dependency. That setting makes a failure ambiguous. It also forces lower
bounds on unrelated packages only to keep the resolution installable.

The floor leg SHALL resolve the protobuf specifier from `pyproject.toml` downward. It SHALL select the lowest
*installable* version in the declared range, so it skips yanked releases. The latest leg SHALL select the newest
published release. Both legs SHALL print the resolved protobuf version before they run the suite, so a failure names the
version that caused it. Both legs SHALL run the suite without a second resolution of the version that they pinned.

The latest leg has no pin, so its result can change over time. A new protobuf release can make the leg fail with no
change to the repository. That failure is the intended early warning that a protobuf release broke postgast. The
workflow SHALL NOT pin the version to stop the failure. The job SHALL NOT use `continue-on-error`, because a failure
that does not fail CI gives no warning.

#### Scenario: Floor is exercised

- **WHEN** the compatibility job runs its floor leg
- **THEN** it resolves the lowest installable protobuf version that `dependencies` permits and prints it
- **AND** the test suite passes

#### Scenario: Latest release is exercised

- **WHEN** the compatibility job runs its latest leg
- **THEN** it resolves the newest protobuf release for the Python version of the job and prints it
- **AND** the test suite passes

#### Scenario: Neither version is hardcoded

- **WHEN** the protobuf floor in `pyproject.toml` `dependencies` is changed
- **THEN** the compatibility job exercises the new floor without any edit to the workflow file

#### Scenario: Only protobuf is moved

- **WHEN** either leg resolves its protobuf version
- **THEN** every other dependency stays at the version that the `test` job resolves
- **AND** no unrelated package needs a lower bound only to keep this job installable

#### Scenario: Mismatched floor fails CI

- **WHEN** the declared floor is lower than the protobuf version required to import `pg_query_pb2`
- **THEN** the floor leg fails

#### Scenario: A breaking protobuf release fails CI

- **WHEN** a newly published protobuf release cannot load the committed descriptor set
- **THEN** the latest leg fails rather than being skipped or downgraded to a warning

#### Scenario: Job runs on a single OS

- **WHEN** the compatibility job is scheduled
- **THEN** it runs on Linux only, since protobuf runtime compatibility is not platform-dependent
