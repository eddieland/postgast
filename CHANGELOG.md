# Changelog

This file lists the changes in each release of postgast. The top section, marked unreleased, lists the changes since the
last release. A change that can break existing code has a **Breaking:** label. The
[GitHub releases](https://github.com/eddieland/postgast/releases) list every pull request.

## 0.5.0 (unreleased)

### Added

- New function `version_info` returns the versions of postgast, PostgreSQL, libpg_query, `protobuf`, and Python, with
  the platform. New constant `LIBPG_QUERY_PATH` holds the path of the loaded libpg_query library
  ([#177](https://github.com/eddieland/postgast/pull/177)).
- New class `OffsetMap` and function `char_index` convert UTF-8 byte offsets to `str` indexes. Node `location` fields,
  `RawStmt.stmt_location`, and scan token `start` and `end` are byte offsets
  ([#166](https://github.com/eddieland/postgast/issues/166)).
- New argument `normalize(sql, utility_only=True)` calls `pg_query_normalize_utility`. It replaces only the constants
  that can hold a secret in utility statements, such as role passwords and subscription connection strings. It leaves
  DML unchanged ([#167](https://github.com/eddieland/postgast/issues/167)).
- New function `split_slices` returns the position of each statement as a `slice` of the input `str`. The slices use
  character indexes, so `sql[s]` returns the text that `split` returns
  ([#168](https://github.com/eddieland/postgast/issues/168)).
- `parse` and `summary` take new keyword arguments. `mode` takes a `ParseMode` value and parses a PL/pgSQL expression, a
  PL/pgSQL assignment, or a type name. `standard_conforming_strings`, `backslash_quote`, and `escape_string_warning` set
  the PostgreSQL settings that change how string literals are read
  ([#175](https://github.com/eddieland/postgast/issues/175)).
- `fingerprint` takes new keyword arguments `ignore_aliases`, `include_schema`, and `full_relname`. They change how the
  fingerprint treats table references. `ignore_aliases=True, include_schema=True` gives the fingerprint of libpg_query
  17 and earlier. `fingerprint` also takes the parser arguments of `parse`
  ([#176](https://github.com/eddieland/postgast/issues/176)).
- New argument `format_sql(sql, check=True)` parses the output and compares its tree with the input tree. If the trees
  differ, `format_sql` raises the new `FormatCheckError`, which holds both texts
  ([#171](https://github.com/eddieland/postgast/issues/171)).
- New `postgast` command, also available as `python -m postgast`. Its commands are `format`, `normalize`, `fingerprint`,
  `parse`, and `split`. A syntax error gives exit status 1 and the line and column of the error
  ([#170](https://github.com/eddieland/postgast/issues/170)).
- New sets `UNRESERVED_KEYWORDS`, `COL_NAME_KEYWORDS`, `TYPE_FUNC_NAME_KEYWORDS`, `RESERVED_KEYWORDS`, and
  `ALL_KEYWORDS` hold the PostgreSQL keywords by category. `scripts/generate_keywords.py` generates them from the
  vendored `kwlist.h`. New function `quote_ident` quotes an identifier only when PostgreSQL requires it, with the rules
  of the PostgreSQL `quote_ident()` function ([#174](https://github.com/eddieland/postgast/issues/174)).
- New class `Transformer` changes a parse tree in place. A `visit_<TypeName>` method can change the node, replace it,
  remove it, or skip its children. The `ancestors` property and `find_ancestor` method give the path to the node
  ([#169](https://github.com/eddieland/postgast/issues/169)).
- The typed wrappers in `postgast.nodes` take keyword arguments, for example `RangeVar(relname="t", inh=True)`. Each
  property has a setter that writes to the protobuf message. New method `AstNode.to_dict()` returns the tree as plain
  `dict` and `list` values ([#173](https://github.com/eddieland/postgast/issues/173)).

### Changed

- **Breaking:** `format_sql` uses the `libpg_query` pretty printer, the printer of `deparse(pretty_print=True)`. The
  output keeps the comments of a SQL string, and the output style changes. New arguments `indent_size`,
  `max_line_length`, and `commas_start_of_line` set the layout. The default line length is 80 in place of 88.
  `line_width` is deprecated and gives a `DeprecationWarning`. `postgast format` calls `format_sql`, so each statement
  ends with a semicolon ([#188](https://github.com/eddieland/postgast/issues/188)).
- The `PgQueryError` docs now say that `cursorpos` counts characters, not bytes. The old docs showed a byte conversion
  that gave the wrong position for SQL text with multibyte characters
  ([#166](https://github.com/eddieland/postgast/issues/166)).

## 0.4.0 (2026-12-17)

### Added

- New function `statement_locks` returns the lock that each DDL statement takes on each relation. It also tells whether
  the statement rewrites or scans the table. When the answer depends on the database, the value is `None` and a note
  tells why ([#157](https://github.com/eddieland/postgast/issues/157)).
- New function `statement_dependencies` returns the relations, functions, and types that each statement uses. It leaves
  out CTE names, built-in types, and the object that the statement creates. It reads `LANGUAGE sql` function bodies
  ([#158](https://github.com/eddieland/postgast/issues/158)).
- New functions `extract_matview_identity` and `extract_policy_identity` return the identity of a
  `CREATE MATERIALIZED VIEW` and a `CREATE POLICY` statement. `to_drop` accepts `CREATE POLICY` and returns
  `DROP POLICY name ON table` ([#159](https://github.com/eddieland/postgast/issues/159)).
- New attribute `postgast.__version__` holds the postgast release. New constants `PG_VERSION` and `PG_VERSION_NUM` hold
  the version of the PostgreSQL parser. New constant `LIBPG_QUERY_VERSION` holds the vendored libpg_query release
  ([#165](https://github.com/eddieland/postgast/pull/165)).

### Changed

- The `Changelog` link in the package metadata opens `CHANGELOG.md` in place of the GitHub releases page
  ([#156](https://github.com/eddieland/postgast/pull/156)).

## 0.3.0 (2026-12-16)

### Packaging

- Each platform now has one wheel, tagged `py3-none-<platform>`, in place of one wheel per CPython version. The same
  wheel installs on Python 3.10 and later, including Python versions released after this release. The release build
  tests each wheel on Python 3.10 through 3.15 ([#141](https://github.com/eddieland/postgast/pull/141)).
- New wheels for Linux armv7l, macOS x86_64, and Windows ARM64 ([#127](https://github.com/eddieland/postgast/pull/127)).
- The sdist holds only source files. A source build on another architecture, such as piwheels on armv7l, now works
  ([#127](https://github.com/eddieland/postgast/pull/127)).
- The package metadata uses `e@eddie.land` as the author email ([#135](https://github.com/eddieland/postgast/pull/135)).

### Parser

- Update `libpg_query` to 18.1.0 ([#134](https://github.com/eddieland/postgast/pull/134)).

### Deparse

- `deparse` takes keyword options for the `libpg_query` deparser: `pretty_print`, `comments_from`, `indent_size`,
  `max_line_length`, `trailing_newline`, and `commas_start_of_line`. With `comments_from`, the comments in the original
  SQL text appear in the output. Calls without options return the same text as before
  ([#137](https://github.com/eddieland/postgast/issues/137)).

### Summary

- New function `summary` binds `pg_query_summary`. It returns the tables that a query uses, each with a context
  (`Select`, `DML`, `DDL`, or `Call`). It also returns aliases, CTE names, functions, filter columns, statement types,
  and an optional truncated query. Unlike `extract_tables`, it does not list CTE references as tables
  ([#136](https://github.com/eddieland/postgast/issues/136)).

### Documentation

- The `split()` docs state that only `method="scanner"` keeps the whitespace and comments before each statement
  ([#142](https://github.com/eddieland/postgast/pull/142)).

## 0.2.0 (2026-09-23)

- Add `format_sql`, a SQL pretty printer, with a configurable line width.
- Add identity extraction for views, indexes, sequences, and schemas.
- Update `libpg_query` to 18.0.0 (PostgreSQL 18).
- Build the protobuf message classes from a committed descriptor set in place of protoc gencode. postgast now works with
  any `protobuf` release from 5.29.
- **Breaking:** postgast registers its descriptors in a private pool, `pg_query_pb2.DESCRIPTOR_POOL`. The default pool
  (`descriptor_pool.Default()`) no longer holds `pg_query.proto`. Look up postgast message types in
  `pg_query_pb2.DESCRIPTOR_POOL`.

## 0.1.0 (2026-02-26)

- Fix child node iteration in the `walk` module.
- Documentation fixes.

## 0.0.1 to 0.0.3 (2026-02-23 to 2026-02-26)

- First releases: parse, deparse, normalize, fingerprint, split, and scan through `libpg_query`.
