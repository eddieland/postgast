"""Functional tests for format_sql: round-trip, idempotency, error handling."""

from __future__ import annotations

from typing import Final

import pytest

from postgast import PgQueryError, deparse, format_sql, parse

# ── Round-trip: formatting preserves semantics ─────────────────────

ROUND_TRIP_CASES: Final = [
    "SELECT 1",
    "SELECT a, b, c FROM t",
    "SELECT * FROM t WHERE x = 1",
    "SELECT * FROM t WHERE a = 1 AND b = 2",
    "SELECT * FROM t ORDER BY a DESC NULLS LAST",
    "SELECT * FROM t LIMIT 10 OFFSET 5",
    "SELECT DISTINCT a FROM t",
    "SELECT count(*) FROM t GROUP BY a HAVING count(*) > 1",
    "SELECT * FROM a JOIN b ON a.id = b.a_id",
    "SELECT * FROM a LEFT JOIN b ON a.id = b.a_id",
    "SELECT * FROM a CROSS JOIN b",
    "SELECT * FROM (SELECT 1 AS x) AS sub",
    "WITH cte AS (SELECT 1) SELECT * FROM cte",
    "SELECT 1 UNION ALL SELECT 2",
    "SELECT 1 INTERSECT SELECT 2",
    "SELECT 1 EXCEPT SELECT 2",
    "INSERT INTO t (a) VALUES (1)",
    "INSERT INTO t SELECT * FROM s",
    "INSERT INTO t (a, b) VALUES (1, 2) ON CONFLICT (a) DO NOTHING",
    "INSERT INTO t (a, b) VALUES (1, 2) ON CONFLICT (a) DO UPDATE SET b = EXCLUDED.b",
    "INSERT INTO users (name) VALUES ('Bob') RETURNING id",
    "UPDATE t SET a = 1 WHERE b = 2",
    "UPDATE users SET name = 'bar' WHERE id = 1 RETURNING id, name",
    "DELETE FROM t WHERE a = 1",
    "DELETE FROM users WHERE id = 1 RETURNING id",
    "CREATE TABLE t (id integer PRIMARY KEY, name text NOT NULL)",
    "CREATE TABLE IF NOT EXISTS users (id integer)",
    "CREATE INDEX idx ON t (a)",
    "CREATE UNIQUE INDEX idx_email ON users (email)",
    "CREATE INDEX idx_active ON users (name) WHERE active = true",
    "CREATE VIEW v AS SELECT 1",
    "CREATE OR REPLACE VIEW v AS SELECT 1",
    "ALTER TABLE t ADD COLUMN x integer",
    "ALTER TABLE users DROP COLUMN age",
    "ALTER TABLE users ADD CONSTRAINT users_pkey PRIMARY KEY (id)",
    "DROP TABLE t",
    "DROP TABLE IF EXISTS t CASCADE",
    "DROP INDEX idx_users_name",
    "DROP VIEW active_users",
    "SELECT CASE WHEN x = 1 THEN 'a' ELSE 'b' END FROM t",
    "SELECT COALESCE(a, b) FROM t",
    "SELECT GREATEST(a, b), LEAST(c, d) FROM t",
    "SELECT NULLIF(a, 0) FROM t",
    "SELECT * FROM t WHERE x IN (1, 2, 3)",
    "SELECT * FROM t WHERE x NOT IN (1, 2, 3)",
    "SELECT * FROM t WHERE name LIKE '%foo%'",
    "SELECT * FROM t WHERE EXISTS (SELECT 1 FROM s WHERE s.id = t.id)",
    "SELECT * FROM t WHERE x BETWEEN 1 AND 10",
    "SELECT x::integer FROM t",
    "SELECT * FROM t WHERE x IS NULL",
    "SELECT * FROM t WHERE x IS NOT NULL",
    "SELECT * FROM t WHERE x IS TRUE",
    "SELECT * FROM t WHERE x IS NOT FALSE",
    "SELECT * FROM t WHERE NOT active",
    "SELECT ARRAY[1, 2, 3]",
    "SELECT * FROM t WHERE id = $1",
    "SELECT count(DISTINCT status) FROM orders",
    "SELECT row_number() OVER (PARTITION BY dept ORDER BY salary DESC) FROM employees",
    "SELECT public.users.id FROM public.users",
    "SELECT 3.14",
    "SELECT true, false",
    "SELECT 'hello'",
    "SELECT a + b FROM t",
    "SELECT * FROM t WHERE x <> 1",
    "(SELECT count(*) FROM t)",
    "VALUES (1), (2), (3)",
    "SELECT * FROM a NATURAL JOIN b",
    "SELECT * FROM a NATURAL LEFT JOIN b",
    "ALTER TABLE t ALTER COLUMN x TYPE integer",
    "ALTER TABLE t ALTER COLUMN x TYPE integer USING x::integer",
    "SELECT count(*) FILTER (WHERE x > 0) FROM t",
    # ── Identifier quoting ──
    'SELECT "order" FROM t',
    'SELECT * FROM "user"',
    'SELECT "MyColumn" FROM t',
    'SELECT "weird""name" FROM t',
    'SELECT * FROM "MySchema"."user" AS "MyAlias"',
    # ── Boolean parenthesization ──
    "SELECT * FROM t WHERE (a = 1 OR b = 2) AND (c = 3 OR d = 4)",
    "SELECT * FROM t WHERE a = 1 AND (b = 2 OR c = 3)",
    "SELECT * FROM t WHERE NOT (a = 1 AND b = 2)",
    "SELECT * FROM t WHERE a = 1 AND b = 2 OR c = 3",
    "SELECT * FROM t WHERE a = 1 OR (b = 2 AND (c = 3 OR d = 4))",
    # ── Arithmetic precedence ──
    "SELECT (a + b) * c FROM t",
    "SELECT a + b * c FROM t",
    "SELECT a * (b + c) FROM t",
    "SELECT a - (b - c) FROM t",
    "SELECT a - b - c FROM t",
    "SELECT (a + b)::integer FROM t",
    "SELECT -a * b FROM t",
    # ── Window frames ──
    "SELECT sum(x) OVER (ORDER BY y ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM t",
    "SELECT sum(x) OVER (ORDER BY y RANGE BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) FROM t",
    "SELECT sum(x) OVER (ORDER BY y GROUPS BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM t",
    "SELECT sum(x) OVER (ORDER BY y ROWS UNBOUNDED PRECEDING) FROM t",
    "SELECT sum(x) OVER (ORDER BY y ROWS BETWEEN 5 PRECEDING AND CURRENT ROW) FROM t",
    "SELECT sum(x) OVER (ORDER BY y RANGE BETWEEN CURRENT ROW AND 10 FOLLOWING) FROM t",
    "SELECT sum(x) OVER (ORDER BY y GROUPS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW EXCLUDE TIES) FROM t",
    # ── DISTINCT ON ──
    "SELECT DISTINCT ON (a) a, b FROM t ORDER BY a, b",
    "SELECT DISTINCT ON (a, b) a, b, c FROM t ORDER BY a, b",
    # ── Locking clauses ──
    "SELECT * FROM t WHERE id = 1 FOR UPDATE",
    "SELECT * FROM t FOR SHARE SKIP LOCKED",
    "SELECT * FROM t1, t2 FOR UPDATE OF t1 NOWAIT",
    "SELECT * FROM t FOR NO KEY UPDATE",
    "SELECT * FROM t FOR KEY SHARE",
    "SELECT * FROM t FOR KEY SHARE OF t",
    "SELECT * FROM t FOR SHARE NOWAIT",
    "SELECT * FROM t1, t2 FOR UPDATE OF t1, t2",
    # ── Grouping sets ──
    "SELECT a, b, count(*) FROM t GROUP BY ROLLUP (a, b)",
    "SELECT a, b, count(*) FROM t GROUP BY CUBE (a, b)",
    "SELECT a, count(*) FROM t GROUP BY GROUPING SETS ((a), ())",
    # ── TABLESAMPLE ──
    "SELECT * FROM t TABLESAMPLE BERNOULLI(10)",
    "SELECT * FROM t TABLESAMPLE SYSTEM(50) REPEATABLE(42)",
    # ── ROW constructors ──
    "SELECT ROW(1, 2, 3)",
    "SELECT (1, 2, 3)",
    # ── Subquery column aliases ──
    "SELECT * FROM (VALUES (1, 2), (3, 4)) AS t(a, b)",
    "SELECT * FROM generate_series(1, 10) AS g(n)",
    'SELECT * FROM (VALUES (1)) AS t("Order", "MyCol")',
    # ── LATERAL ──
    "SELECT * FROM t, LATERAL (SELECT * FROM s WHERE s.id = t.id) AS sub",
    "SELECT * FROM t, LATERAL generate_series(1, t.n) AS g(n)",
    # ── Recursive CTEs ──
    "WITH RECURSIVE cte AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM cte WHERE n < 10) SELECT * FROM cte",
    # ── ON CONFLICT with WHERE ──
    "INSERT INTO t (a, b) VALUES (1, 2) ON CONFLICT (a) DO UPDATE SET b = EXCLUDED.b WHERE t.b <> EXCLUDED.b",
    # ── ON CONFLICT ON CONSTRAINT ──
    "INSERT INTO t (a, b) VALUES (1, 2) ON CONFLICT ON CONSTRAINT t_pkey DO NOTHING",
    # ── Chained set operations ──
    "SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3",
    "SELECT 1 INTERSECT ALL SELECT 1",
    "SELECT 1 EXCEPT ALL SELECT 2",
    # ── UPDATE with FROM ──
    "UPDATE t SET a = s.a FROM s WHERE t.id = s.id",
    "UPDATE t SET a = 1, b = 2, c = 3 WHERE id = 1",
    # ── DELETE with USING ──
    "DELETE FROM t USING s WHERE t.id = s.id",
    # ── Array subscripts and slices ──
    "SELECT arr[1] FROM t",
    "SELECT arr[1:3] FROM t",
    # ── Aggregate ORDER BY ──
    "SELECT array_agg(x ORDER BY x DESC) FROM t",
    "SELECT string_agg(name, ', ' ORDER BY name) FROM t",
    "SELECT array_agg(name ORDER BY last_name, first_name) FROM users",
    # ── Multiple FILTER clauses ──
    "SELECT a, count(*) FILTER (WHERE b > 0), sum(c) FILTER (WHERE d = 1) FROM t GROUP BY a",
    # ── IS DISTINCT FROM / IS NOT DISTINCT FROM ──
    "SELECT * FROM t WHERE a IS DISTINCT FROM b",
    "SELECT * FROM t WHERE a IS NOT DISTINCT FROM b",
    # ── ANY / ALL sublinks ──
    "SELECT * FROM t WHERE x = ANY(SELECT id FROM s)",
    "SELECT * FROM t WHERE x > ALL(SELECT id FROM s)",
    # ── ANY with array ──
    "SELECT * FROM t WHERE x > ANY(ARRAY[1, 2, 3])",
    # ── ILIKE ──
    "SELECT * FROM t WHERE name ILIKE '%foo%'",
    # ── NOT BETWEEN ──
    "SELECT * FROM t WHERE x NOT BETWEEN 1 AND 10",
    # ── String concatenation ──
    "SELECT a || b FROM t",
    # ── Boolean IS UNKNOWN ──
    "SELECT * FROM t WHERE x IS UNKNOWN",
    "SELECT * FROM t WHERE x IS NOT UNKNOWN",
    "SELECT * FROM t WHERE x IS NOT TRUE",
    "SELECT * FROM t WHERE x IS FALSE",
    # ── JOIN varieties ──
    "SELECT * FROM a FULL JOIN b ON a.id = b.id",
    "SELECT * FROM a RIGHT JOIN b ON a.id = b.id",
    "SELECT * FROM a JOIN b USING (id)",
    "SELECT * FROM a LEFT JOIN b ON a.id = b.a_id LEFT JOIN c ON b.id = c.b_id",
    # ── Subquery in SELECT (scalar sublink) ──
    "SELECT (SELECT count(*) FROM s) AS cnt FROM t",
    # ── Multiple RETURNING targets ──
    "DELETE FROM t WHERE id = 1 RETURNING id, name, created_at",
    "INSERT INTO t (a) VALUES (1) RETURNING id, a + 1 AS next_a",
    # ── RETURNING WITH (OLD/NEW AS ...) (PostgreSQL 18) ──
    "UPDATE t SET a = 1 RETURNING WITH (OLD AS o) o.a, a",
    "UPDATE t SET a = 1 RETURNING WITH (OLD AS o, NEW AS n) o.a, n.a",
    "INSERT INTO t (a) VALUES (1) RETURNING WITH (NEW AS n) n.a",
    "DELETE FROM t WHERE id = 1 RETURNING WITH (OLD AS o) o.id",
    # ── DROP varieties ──
    "DROP SCHEMA IF EXISTS myschema CASCADE",
    "DROP TABLE IF EXISTS a, b CASCADE",
    "DROP VIEW IF EXISTS v CASCADE",
    "DROP INDEX IF EXISTS idx CASCADE",
    "DROP FUNCTION IF EXISTS myfunc CASCADE",
    "DROP MATERIALIZED VIEW IF EXISTS mv CASCADE",
    # ── Window frame EXCLUDE GROUP / CURRENT ROW ──
    "SELECT sum(x) OVER (ORDER BY y ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING EXCLUDE GROUP) FROM t",
    "SELECT sum(x) OVER (ORDER BY y ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING EXCLUDE CURRENT ROW) FROM t",
    # ── CASE with argument (searched CASE) ──
    "SELECT CASE x WHEN 1 THEN 'a' WHEN 2 THEN 'b' ELSE 'c' END FROM t",
    # ── Nested CASE ──
    "SELECT CASE WHEN a = 1 THEN CASE WHEN b = 2 THEN 'x' ELSE 'y' END ELSE 'z' END FROM t",
    # ── Nested subqueries ──
    "SELECT * FROM (SELECT * FROM (SELECT 1 AS x) AS inner_sub) AS outer_sub",
    # ── Subquery in FROM with JOIN ──
    "SELECT * FROM (SELECT id FROM t) AS sub JOIN s ON sub.id = s.id",
    # ── Multiple CTEs ──
    "WITH a AS (SELECT 1 AS x), b AS (SELECT 2 AS y) SELECT * FROM a, b",
    # ── CTE wrapping INSERT ──
    "WITH cte AS (INSERT INTO t (a) VALUES (1) RETURNING *) SELECT * FROM cte",
    # ── INSERT with multiple value rows ──
    "INSERT INTO t (a, b) VALUES (1, 2), (3, 4), (5, 6)",
    # ── Multiple FROM items ──
    "SELECT * FROM a, b WHERE a.id = b.a_id",
    # ── Complex WHERE with subquery ──
    "SELECT * FROM t WHERE x IN (1, 2, 3) AND y > (SELECT avg(y) FROM t)",
    # ── Many-clause WHERE ──
    "SELECT * FROM t WHERE a = 1 AND b = 2 AND c = 3 AND d = 4 AND e = 5",
    # ── Boolean expressions in SELECT list ──
    "SELECT a > b AS is_greater, a = b OR a IS NULL AS matches FROM t",
    # ── Type precision and arrays ──
    "SELECT 1::numeric(10, 2)",
    "CREATE TABLE t (tags text[])",
    "CREATE TABLE t (matrix integer[][])",
    # ── CREATE TABLE with various constraints ──
    "CREATE TABLE t (id serial PRIMARY KEY, name text DEFAULT 'unknown')",
    "CREATE TABLE t (age integer CHECK (age > 0))",
    "CREATE TABLE t (a integer, b integer, UNIQUE (a, b))",
    "CREATE TABLE t (user_id integer REFERENCES users (id))",
    "CREATE TABLE orders (id integer, user_id integer, FOREIGN KEY (user_id) REFERENCES users (id))",
    "CREATE TABLE t (a integer, CONSTRAINT positive_a CHECK (a > 0))",
    "CREATE TABLE t (a integer NULL)",
    # ── GENERATED identity columns ──
    "CREATE TABLE t (id integer GENERATED ALWAYS AS IDENTITY)",
    "CREATE TABLE t (id integer GENERATED BY DEFAULT AS IDENTITY)",
    # ── Table inheritance ──
    "CREATE TABLE child (extra text) INHERITS (parent)",
    # ── CREATE INDEX varieties ──
    "CREATE INDEX idx_name ON t USING gin (tags)",
    "CREATE INDEX idx_lower ON t (lower(name))",
    "CREATE INDEX CONCURRENTLY idx_name ON t (name)",
    # ── CREATE VIEW with column aliases ──
    "CREATE VIEW v (col1, col2) AS SELECT a, b FROM t",
    "CREATE OR REPLACE VIEW v AS SELECT a, b FROM t WHERE a > 0",
    # ── ALTER TABLE varieties ──
    "ALTER TABLE t ALTER COLUMN x SET NOT NULL",
    "ALTER TABLE t ALTER COLUMN x DROP NOT NULL",
    "ALTER TABLE t ADD CONSTRAINT t_pkey PRIMARY KEY (id)",
    "ALTER TABLE t ADD CONSTRAINT positive_a CHECK (a > 0)",
    "ALTER TABLE t DROP COLUMN x CASCADE",
    "ALTER TABLE t ALTER COLUMN x TYPE text USING x::text",
    # ── Parenthesized SELECT ──
    "(SELECT 1)",
    # ── GREATEST / LEAST with more args ──
    "SELECT GREATEST(a, b, c) FROM t",
    # ── Negative literal ──
    "SELECT -1",
]


@pytest.mark.parametrize("sql", ROUND_TRIP_CASES)
def test_round_trip(sql: str) -> None:
    """Formatted SQL parses to the same AST as the original."""
    formatted = format_sql(sql)
    assert deparse(parse(formatted)) == deparse(parse(sql)), f"Round-trip failed for: {sql}\nFormatted:\n{formatted}"


# ── Idempotency: formatting twice == formatting once ───────────────


@pytest.mark.parametrize("sql", ROUND_TRIP_CASES)
def test_idempotency(sql: str) -> None:
    once = format_sql(sql)
    twice = format_sql(once)
    assert twice == once, f"Not idempotent for: {sql}\nOnce:\n{once}\nTwice:\n{twice}"


# ── Error handling ─────────────────────────────────────────────────


def test_invalid_sql_raises() -> None:
    with pytest.raises(PgQueryError):
        format_sql("NOT VALID SQL ???")


# ── Fallback for unhandled statement types ─────────────────────────


def test_fallback_unhandled_statement() -> None:
    result = format_sql("LISTEN channel")
    assert deparse(parse(result)) == deparse(parse("LISTEN channel"))
    assert "channel" in result.lower()


def test_fallback_mixed_statements() -> None:
    result = format_sql("SELECT 1; LISTEN channel")
    assert "SELECT" in result
    assert "channel" in result.lower()
    assert len(parse(result).stmts) == 2


# ── format_sql accepts a ParseResult directly ─────────────────────


def test_format_accepts_parse_result() -> None:
    tree = parse("SELECT 1")
    assert format_sql(tree) == format_sql("SELECT 1")


# ── WHERE clause-per-line layout ──────────────────────────────────


def test_where_and_clause_per_line() -> None:
    sql = "SELECT * FROM t WHERE a = 1 AND b = 2 AND c = 3"
    result = format_sql(sql).rstrip(";")
    lines = [line.rstrip() for line in result.splitlines()]
    where_idx = next(i for i, line in enumerate(lines) if line.strip().startswith("WHERE"))
    clause_lines = [lines[where_idx + i].strip() for i in range(1, 4)]
    assert clause_lines == ["a = 1", "AND b = 2", "AND c = 3"]


# ── Top-level VALUES ─────────────────────────────────────────────


def test_top_level_values() -> None:
    sql = "VALUES (1), (2), (3)"
    result = format_sql(sql)
    assert "VALUES" in result
    assert deparse(parse(result)) == deparse(parse(sql))


# ── Comments ──────────────────────────────────────────────────────


def test_comments_are_kept() -> None:
    sql = "-- count rows\nSELECT count(*) /* all */ FROM t"
    result = format_sql(sql, check=True)
    assert result.startswith("-- count rows\n")
    assert "/* all */" in result


def test_semicolon_goes_before_trailing_line_comment() -> None:
    result = format_sql("SELECT a FROM t -- recent rows", check=True)
    assert result == "SELECT a\nFROM t;\n-- recent rows"
    assert len(parse(result).stmts) == 1


def test_comment_stays_with_its_statement() -> None:
    sql = "SELECT 1; -- after first\n-- before second\nSELECT 2"
    first, second = format_sql(sql, check=True).split("\n\n")
    assert first == "SELECT 1;\n-- after first"
    assert second == "-- before second\nSELECT 2;"


def test_comments_with_non_ascii_text() -> None:
    sql = "SELECT 'ü' AS a; -- prüfen\n-- zweite Abfrage\nSELECT 2"
    result = format_sql(sql, check=True)
    assert "-- prüfen" in result
    assert "-- zweite Abfrage\nSELECT 2;" in result


def test_parse_result_input_has_no_comments() -> None:
    assert format_sql(parse("SELECT 1 -- note")) == "SELECT 1;"


# ── Layout options ────────────────────────────────────────────────


def test_indent_size() -> None:
    sql = "SELECT a FROM t WHERE a = 1 AND b = 2"
    assert "\n  a = 1\n  AND b = 2" in format_sql(sql, indent_size=2)


def test_commas_start_of_line() -> None:
    sql = "SELECT aaaaaaaaaa, bbbbbbbbbb, cccccccccc FROM t"
    result = format_sql(sql, max_line_length=20, commas_start_of_line=True)
    assert "\n    , bbbbbbbbbb" in result


def test_max_line_length_wraps_lists() -> None:
    sql = "SELECT aaaaaaaaaa, bbbbbbbbbb, cccccccccc FROM t"
    assert format_sql(sql).startswith("SELECT aaaaaaaaaa, bbbbbbbbbb, cccccccccc\n")
    assert format_sql(sql, max_line_length=20).startswith("SELECT\n    aaaaaaaaaa,\n")


def test_line_width_is_deprecated() -> None:
    sql = "SELECT aaaaaaaaaa, bbbbbbbbbb, cccccccccc FROM t"
    with pytest.warns(DeprecationWarning, match="max_line_length"):
        result = format_sql(sql, line_width=20)
    assert result == format_sql(sql, max_line_length=20)
