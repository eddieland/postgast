from typing import Literal

import pytest

from postgast import PgQueryError, split, split_slices

from .conftest import assert_pg_query_error


class TestSplit:
    """Tests for split() with default method (parser)."""

    def test_single_statement(self):
        result = split("SELECT 1")
        assert result == ["SELECT 1"]

    def test_two_statements(self):
        result = split("SELECT 1; SELECT 2")
        assert len(result) == 2
        assert "SELECT 1" in result[0]
        assert "SELECT 2" in result[1]

    def test_empty_string(self):
        result = split("")
        assert result == []

    def test_empty_semicolons_skipped(self):
        result = split("SELECT 1;;; SELECT 2")
        assert len(result) == 2

    def test_multibyte_utf8(self):
        result = split("SELECT '日本語'; SELECT 1")
        assert len(result) == 2
        assert "日本語" in result[0]
        assert "SELECT 1" in result[1]

    def test_whitespace_only(self):
        result = split("   ")
        assert result == []

    def test_statements_with_comments(self):
        result = split("SELECT 1;\n\n-- comment\nSELECT 2")
        assert len(result) == 2

    def test_documented_example(self):
        """README.md, docs/index.rst, and docs/guide.rst show this exact output."""
        assert split("SELECT 1; SELECT 2;") == ["SELECT 1", "SELECT 2"]


class TestSplitParser:
    """Tests for split() with method='parser'."""

    def test_basic_splitting(self):
        result = split("SELECT 1; SELECT 2", method="parser")
        assert len(result) == 2
        assert "SELECT 1" in result[0]
        assert "SELECT 2" in result[1]

    def test_multibyte_characters(self):
        result = split("SELECT '日本語'; SELECT 1", method="parser")
        assert len(result) == 2
        assert "日本語" in result[0]
        assert "SELECT 1" in result[1]

    def test_empty_string(self):
        result = split("", method="parser")
        assert result == []

    def test_invalid_sql_raises_pg_query_error(self):
        def split_parser(sql: str) -> list[str]:
            return split(sql, method="parser")

        assert_pg_query_error(split_parser, "SELECT '")

    def test_default_method_is_parser(self):
        """split() without method behaves identically to method='parser'."""
        sql = "SELECT 1; SELECT 2"
        assert split(sql) == split(sql, method="parser")


class TestSplitScanner:
    """Tests for split() with method='scanner' (existing behavior)."""

    def test_documented_example(self):
        """docs/guide.rst shows this exact output: the scanner keeps the whitespace before a statement."""
        assert split("SELECT 1; SELECT 2;", method="scanner") == ["SELECT 1", " SELECT 2"]

    def test_basic_splitting(self):
        result = split("SELECT 1; SELECT 2", method="scanner")
        assert len(result) == 2
        assert "SELECT 1" in result[0]
        assert "SELECT 2" in result[1]


class TestSplitErrors:
    def test_invalid_sql_raises_pg_query_error(self):
        assert_pg_query_error(split, "SELECT '")

    def test_invalid_method_raises_value_error(self):
        with pytest.raises(ValueError, match="Unknown split method"):
            split("SELECT 1", method="invalid")  # pyright: ignore[reportArgumentType]


class TestSplitSlices:
    @pytest.mark.parametrize("method", ["parser", "scanner"])
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT 1; SELECT 2",
            "SELECT 'ü'; SELECT '日本語' AS \"名\";\n-- 🐘 comment\nSELECT 3;",
            "/* lead */ SELECT 1;\n\n  INSERT INTO t VALUES ('é');",
            "",
        ],
    )
    def test_slices_match_split(self, sql: str, method: Literal["scanner", "parser"]):
        slices = split_slices(sql, method=method)
        assert [sql[s] for s in slices] == split(sql, method=method)
        assert all(s.step is None for s in slices)

    def test_multibyte_positions(self):
        sql = "SELECT 'ü'; SELECT 2"
        assert split_slices(sql) == [slice(0, 10), slice(12, 20)]

    def test_scanner_includes_leading_whitespace(self):
        sql = "SELECT 1;\n  SELECT 2"
        assert sql[split_slices(sql, method="scanner")[1]] == "\n  SELECT 2"
        assert sql[split_slices(sql, method="parser")[1]] == "SELECT 2"

    def test_line_number(self):
        sql = "SELECT 'ü';\n\nSELECT 2;\nSELECT 3"
        lines = [sql.count("\n", 0, s.start) + 1 for s in split_slices(sql)]
        assert lines == [1, 3, 4]

    def test_unknown_method(self):
        with pytest.raises(ValueError, match="Unknown split method"):
            split_slices("SELECT 1", method="bogus")  # pyright: ignore[reportArgumentType]

    def test_error(self):
        with pytest.raises(PgQueryError):
            split_slices("SELECT 'unterminated", method="scanner")
