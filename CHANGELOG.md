# Changelog

This file lists the changes in each postgast release. Breaking changes before 1.0 have a **Breaking** label.

## 0.3.0 (unreleased)

### Packaging

- Each platform now has one wheel, tagged `py3-none-<platform>`, in place of one wheel per CPython version. The same
  wheel installs on Python 3.10 and later, including Python versions released after this release. The release build
  tests each wheel on Python 3.10 through 3.15. (#141)
- New wheels for Linux armv7l, macOS x86_64, and Windows ARM64. (#127)
- The sdist holds only source files. A source build on another architecture, such as piwheels on armv7l, now works.
  (#127)
- The package metadata uses `e@eddie.land` as the author email. (#135)

### Parser

- Update `libpg_query` to 18.1.0. (#134)

### Deparse

- `deparse` takes keyword options for the `libpg_query` deparser: `pretty_print`, `comments_from`, `indent_size`,
  `max_line_length`, `trailing_newline`, and `commas_start_of_line`. With `comments_from`, the comments in the original
  SQL text appear in the output. Calls without options return the same text as before. (#137)

### Summary

- New function `summary` binds `pg_query_summary`. It returns the tables that a query uses, each with a context
  (`Select`, `DML`, `DDL`, or `Call`). It also returns aliases, CTE names, functions, filter columns, statement types,
  and an optional truncated query. Unlike `extract_tables`, it does not list CTE references as tables. (#136)

### Documentation

- The `split()` docs state that only `method="scanner"` keeps the whitespace and comments before each statement. (#142)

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
