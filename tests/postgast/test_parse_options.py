from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest

from postgast import ParseMode, PgQueryError, parse, parse_plpgsql, summary
from postgast.options import parser_options

if TYPE_CHECKING:
    from collections.abc import Mapping


def _stmt_kind(sql: str, mode: ParseMode | int) -> str | None:
    return parse(sql, mode=mode).stmts[0].stmt.WhichOneof("node")


@pytest.mark.parametrize(
    ("mode", "sql", "kind"),
    [
        (ParseMode.DEFAULT, "SELECT 1", "select_stmt"),
        (ParseMode.TYPE_NAME, "numeric(10,2)[]", "list"),
        (ParseMode.PLPGSQL_EXPR, "a + 1", "select_stmt"),
        (ParseMode.PLPGSQL_ASSIGN1, "x := y + 1", "plassign_stmt"),
        (ParseMode.PLPGSQL_ASSIGN2, "r.f := 1", "plassign_stmt"),
        (ParseMode.PLPGSQL_ASSIGN3, "b.r.f := 1", "plassign_stmt"),
    ],
)
def test_each_mode(mode: ParseMode, sql: str, kind: str) -> None:
    assert _stmt_kind(sql, mode) == kind


def test_expression_needs_mode() -> None:
    with pytest.raises(PgQueryError, match="syntax error"):
        parse("a + 1")


def test_type_name_parts() -> None:
    items = parse("numeric(10,2)[]", mode=ParseMode.TYPE_NAME).stmts[0].stmt.list.items
    assert [item.string.sval for item in items] == ["pg_catalog", "numeric"]


def test_assignment_target() -> None:
    stmt = parse("x := y + 1", mode=ParseMode.PLPGSQL_ASSIGN1).stmts[0].stmt.plassign_stmt
    assert stmt.name == "x"
    assert stmt.nnames == 1


def test_plain_integer_mode() -> None:
    assert _stmt_kind("a + 1", 2) == "select_stmt"


def test_invalid_mode() -> None:
    with pytest.raises(ValueError, match="ParseMode"):
        parse("SELECT 1", mode=9)


def _expressions(node: object) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        mapping = cast("dict[str, Any]", node)
        if "query" in mapping:
            found.append(mapping)
        for value in mapping.values():
            found.extend(_expressions(value))
    elif isinstance(node, list):
        for value in cast("list[Any]", node):
            found.extend(_expressions(value))
    return found


def test_parse_every_plpgsql_expression() -> None:
    sql = """
    CREATE FUNCTION f(a int) RETURNS int LANGUAGE plpgsql AS $$
    DECLARE x int := a + 1;
    BEGIN
      x := x * 2;
      IF x > 10 THEN RETURN x; END IF;
      RETURN a + x;
    END $$;
    """
    expressions = _expressions(parse_plpgsql(sql))
    assert len(expressions) == 4
    modes = {ParseMode(expr.get("parseMode", 0)) for expr in expressions}
    assert modes == {ParseMode.PLPGSQL_EXPR, ParseMode.PLPGSQL_ASSIGN1}
    for expr in expressions:
        tree = parse(expr["query"], mode=expr.get("parseMode", 0))
        assert len(tree.stmts) == 1


def test_standard_conforming_strings_off() -> None:
    sql = r"SELECT 'a\'b'"
    with pytest.raises(PgQueryError):
        parse(sql)
    tree = parse(sql, standard_conforming_strings=False)
    assert tree.stmts[0].stmt.select_stmt.target_list[0].res_target.val.a_const.sval.sval == "a'b"


def test_backslash_quote_off() -> None:
    with pytest.raises(PgQueryError, match="unsafe use"):
        parse(r"SELECT 'a\'b'", standard_conforming_strings=False, backslash_quote=False)


def test_escape_string_warning_off() -> None:
    tree = parse(r"SELECT 'a\nb'", standard_conforming_strings=False, escape_string_warning=False)
    assert tree.stmts[0].stmt.select_stmt.target_list[0].res_target.val.a_const.sval.sval == "a\nb"


def test_defaults_unchanged() -> None:
    sql = "SELECT a, 'x' FROM t WHERE b = 1"
    assert parse(sql) == parse(
        sql,
        mode=ParseMode.DEFAULT,
        standard_conforming_strings=True,
        backslash_quote=True,
        escape_string_warning=True,
    )


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, 0),
        ({"mode": ParseMode.PLPGSQL_EXPR}, 2),
        ({"backslash_quote": False}, 16),
        ({"standard_conforming_strings": False}, 32),
        ({"escape_string_warning": False}, 64),
        ({"mode": 5, "standard_conforming_strings": False, "escape_string_warning": False}, 101),
    ],
)
def test_parser_options_mask(kwargs: Mapping[str, Any], expected: int) -> None:
    args: dict[str, Any] = {
        "mode": ParseMode.DEFAULT,
        "standard_conforming_strings": True,
        "backslash_quote": True,
        "escape_string_warning": True,
        **kwargs,
    }
    assert parser_options(**args) == expected


def test_summary_accepts_mode() -> None:
    result = summary("a + 1", mode=ParseMode.PLPGSQL_EXPR)
    assert list(result.statement_types) == ["SelectStmt"]


def test_summary_accepts_string_settings() -> None:
    sql = r"SELECT 'a\'b' FROM t"
    with pytest.raises(PgQueryError):
        summary(sql)
    result = summary(sql, standard_conforming_strings=False)
    assert [table.table_name for table in result.tables] == ["t"]
