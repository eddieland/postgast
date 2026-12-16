# ddl-analysis Specification

## Purpose

Functions that read a parsed DDL statement and report facts that a migration tool needs before it runs the statement.
The facts come from the SQL text alone. When a fact depends on the database state, the result says so in a note and does
not guess.

## statement_locks

### Requirement: Lock facts for each statement

The module SHALL provide `statement_locks(tree: ParseResult) -> list[StatementLocks]`. The list has one `StatementLocks`
for each statement in `tree.stmts`, in the same order.

`StatementLocks` is a `NamedTuple` with `node_name`, `relations`, `known`, and `notes`. Its `strongest` property returns
the strongest `LockMode` in `relations`, or `None` when `relations` is empty.

Each item of `relations` is a `RelationLock` with `schema`, `name`, `mode`, `rewrite`, `scan`, and `notes`. The function
merges the locks on one relation into one `RelationLock` with the strongest mode.

#### Scenario: Unknown statement

- **WHEN** `statement_locks` reads a statement that it has no rule for, such as `SELECT`
- **THEN** `known` is `False` and `relations` is empty

#### Scenario: Statement without a relation lock

- **WHEN** `statement_locks` reads `CREATE FUNCTION`
- **THEN** `known` is `True` and `relations` is empty

### Requirement: Lock modes follow the PostgreSQL documentation

`LockMode` SHALL be an `IntEnum` with the eight table lock modes of PostgreSQL. The values follow `lockdefs.h`, so a
larger value is a stronger lock. The lock mode for each statement follows the "Explicit Locking" chapter and the
reference page of the statement.

#### Scenario: ALTER TABLE ADD COLUMN

- **WHEN** `statement_locks` reads `ALTER TABLE public.users ADD COLUMN age int`
- **THEN** `relations` holds `public.users` with mode `ACCESS_EXCLUSIVE`, `rewrite` `False`, and `scan` `False`

#### Scenario: Foreign key

- **WHEN** `statement_locks` reads `ALTER TABLE a ADD CONSTRAINT f FOREIGN KEY (x) REFERENCES b`
- **THEN** both `a` and `b` have mode `SHARE_ROW_EXCLUSIVE`
- **AND** `a` has `scan` `True`, and with `NOT VALID` it has `scan` `False`

#### Scenario: CREATE INDEX CONCURRENTLY

- **WHEN** `statement_locks` reads `CREATE INDEX CONCURRENTLY i ON t (x)`
- **THEN** `t` has mode `SHARE_UPDATE_EXCLUSIVE` and `scan` `True`

### Requirement: Rewrites and scans

`rewrite` SHALL be `True` when the statement writes a new copy of the relation. `scan` SHALL be `True` when the
statement reads every row while it holds the lock. A rewrite also counts as a scan.

#### Scenario: Volatile default

- **WHEN** `statement_locks` reads `ALTER TABLE t ADD COLUMN c uuid DEFAULT gen_random_uuid()`
- **THEN** `t` has `rewrite` `True`

#### Scenario: Stable default

- **WHEN** `statement_locks` reads `ALTER TABLE t ADD COLUMN c timestamptz DEFAULT now()`
- **THEN** `t` has `rewrite` `False`

#### Scenario: VACUUM FULL

- **WHEN** `statement_locks` reads `VACUUM FULL a`
- **THEN** `a` has mode `ACCESS_EXCLUSIVE` and `rewrite` `True`

### Requirement: Unknown facts are None with a note

When `rewrite` or `scan` depends on facts outside the SQL text, the value SHALL be `None`. The `notes` of the relation
then tell what the answer depends on.

#### Scenario: ALTER COLUMN TYPE

- **WHEN** `statement_locks` reads `ALTER TABLE a ALTER COLUMN b TYPE text`
- **THEN** `a` has `rewrite` `None` and a note that the rewrite depends on the old type

#### Scenario: SET NOT NULL

- **WHEN** `statement_locks` reads `ALTER TABLE a ALTER COLUMN b SET NOT NULL`
- **THEN** `a` has `scan` `None` and a note about a `CHECK (b IS NOT NULL)` constraint

#### Scenario: Default with an unknown function

- **WHEN** `statement_locks` reads `ALTER TABLE t ADD COLUMN c int DEFAULT my_fn()`
- **THEN** `t` has `rewrite` `None` and a note that names `my_fn()`
