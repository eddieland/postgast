"""Tests for the round-trip check of format_sql (``check=True``)."""

from __future__ import annotations

import pytest

from postgast import FormatCheckError, PgQueryError, format_sql, parse
from postgast.format.formatter import _SqlFormatter  # pyright: ignore[reportPrivateUsage]

from .test_format_output import FORMAT_CASES


def _fixed_output(text: str) -> object:
    def get_output(_self: _SqlFormatter) -> str:
        return text

    return get_output


@pytest.mark.parametrize(
    ("label", "input_sql", "expected"),
    FORMAT_CASES,
    ids=[c[0] for c in FORMAT_CASES],
)
def test_check_passes_for_format_cases(label: str, input_sql: str, expected: str) -> None:  # pyright: ignore[reportUnusedParameter]
    assert format_sql(input_sql, check=True) == expected


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_catalog.btrim(name) FROM t",
        "SELECT trim(name) FROM t",
        "SELECT CAST(a AS pg_catalog.text) FROM t",
        "CREATE TABLE t (a pg_catalog.int4, b text)",
        "SELECT * FROM t WHERE x IN (SELECT x FROM t2)",
        "SELECT * FROM t WHERE x IN (1, 2, 3) AND y > (SELECT avg(y) FROM t)",
        "SELECT 'ü', 1; SELECT 2",
    ],
)
def test_check_accepts_changes_by_design(sql: str) -> None:
    assert format_sql(sql, check=True) == format_sql(sql)


def test_check_rejects_wrong_output(monkeypatch: pytest.MonkeyPatch) -> None:
    original_get_output = _SqlFormatter.get_output

    def wrong_output(self: _SqlFormatter) -> str:
        return original_get_output(self).replace("1", "2")

    monkeypatch.setattr(_SqlFormatter, "get_output", wrong_output)
    sql = "SELECT a FROM t WHERE a > 1"
    with pytest.raises(FormatCheckError) as exc_info:
        format_sql(sql, check=True)
    assert exc_info.value.original == sql
    assert exc_info.value.formatted == "SELECT a\nFROM t\nWHERE a > 2;"


def test_check_rejects_dropped_clause(monkeypatch: pytest.MonkeyPatch) -> None:
    original_get_output = _SqlFormatter.get_output

    def without_where(self: _SqlFormatter) -> str:
        return original_get_output(self).split("\nWHERE")[0]

    monkeypatch.setattr(_SqlFormatter, "get_output", without_where)
    with pytest.raises(FormatCheckError):
        format_sql("SELECT a FROM t WHERE a > 1", check=True)


def test_check_rejects_extra_qualifier(monkeypatch: pytest.MonkeyPatch) -> None:
    original_get_output = _SqlFormatter.get_output

    def qualified(self: _SqlFormatter) -> str:
        return original_get_output(self).replace("FROM t", "FROM other.t")

    monkeypatch.setattr(_SqlFormatter, "get_output", qualified)
    with pytest.raises(FormatCheckError):
        format_sql("SELECT a FROM t", check=True)


def test_check_with_parse_result_reports_deparsed_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_SqlFormatter, "get_output", _fixed_output("SELECT 2"))
    with pytest.raises(FormatCheckError) as exc_info:
        format_sql(parse("select 1"), check=True)
    assert exc_info.value.original == "SELECT 1"
    assert exc_info.value.formatted == "SELECT 2;"


def test_check_does_not_change_input_tree() -> None:
    tree = parse("SELECT pg_catalog.btrim(a) FROM t WHERE x IN (SELECT 1)")
    before = tree.SerializeToString()
    format_sql(tree, check=True)
    assert tree.SerializeToString() == before


def test_check_raises_parse_error_for_unparsable_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_SqlFormatter, "get_output", _fixed_output("SELECT FROM WHERE"))
    with pytest.raises(PgQueryError):
        format_sql("SELECT 1", check=True)


def test_check_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_SqlFormatter, "get_output", _fixed_output("SELECT FROM WHERE"))
    assert format_sql("SELECT 1") == "SELECT FROM WHERE;"


def test_check_with_empty_input() -> None:
    assert format_sql("", check=True) == ""
