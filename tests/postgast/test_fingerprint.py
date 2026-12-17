from collections.abc import Mapping

import pytest

from postgast import ParseMode, PgQueryError, fingerprint

from .conftest import assert_pg_query_error


class TestFingerprint:
    def test_simple_fingerprint(self):
        result = fingerprint("SELECT 1")
        assert result.fingerprint != 0
        assert isinstance(result.fingerprint, int)
        assert len(result.hex) > 0
        assert isinstance(result.hex, str)

    def test_equivalent_queries_match(self):
        r1 = fingerprint("SELECT * FROM t WHERE id = 1")
        r2 = fingerprint("SELECT * FROM t WHERE id = 2")
        assert r1.fingerprint == r2.fingerprint
        assert r1.hex == r2.hex

    def test_different_queries_differ(self):
        r1 = fingerprint("SELECT 1")
        r2 = fingerprint("SELECT * FROM t")
        assert r1.fingerprint != r2.fingerprint

    def test_invalid_sql_raises_pg_query_error(self):
        assert_pg_query_error(fingerprint, "SELEC * FROM t")


class TestFingerprintResult:
    def test_named_tuple_unpacking(self):
        fp, hex_str = fingerprint("SELECT 1")
        assert isinstance(fp, int)
        assert isinstance(hex_str, str)

    def test_named_field_access(self):
        result = fingerprint("SELECT 1")
        assert isinstance(result.fingerprint, int)
        assert isinstance(result.hex, str)


class TestFingerprintOptions:
    @pytest.mark.parametrize(
        ("first", "second", "kwargs"),
        [
            ("SELECT * FROM a.t", "SELECT * FROM b.t", {"include_schema": True}),
            ("SELECT * FROM t x", "SELECT * FROM u x", {"ignore_aliases": True}),
            ("SELECT * FROM orders_2024_01", "SELECT * FROM orders_2025_12", {"full_relname": True}),
        ],
    )
    def test_flag_separates_pair(self, first: str, second: str, kwargs: Mapping[str, bool]):
        assert fingerprint(first) == fingerprint(second)
        assert fingerprint(first, **kwargs) != fingerprint(second, **kwargs)

    @pytest.mark.parametrize(
        ("sql", "expected"),
        [
            ("SELECT * FROM a.t", "6818c3f70b2dc555"),
            ("SELECT * FROM b.t", "14d337c39120a056"),
            ("SELECT * FROM t x", "b58f9b7bcb0bbfa5"),
            ("SELECT * FROM u x", "6f1758e84d11d54f"),
            ("SELECT * FROM orders_2024_01", "0e612f391ad711b8"),
        ],
    )
    def test_pg17_compat_values(self, sql: str, expected: str):
        assert fingerprint(sql, ignore_aliases=True, include_schema=True).hex == expected

    @pytest.mark.parametrize(
        ("sql", "expected"),
        [
            ("SELECT * FROM a.t", "b58f9b7bcb0bbfa5"),
            ("SELECT * FROM t x", "60eb7bae7474b60e"),
            ("SELECT * FROM orders_2024_01", "0e612f391ad711b8"),
        ],
    )
    def test_defaults_unchanged(self, sql: str, expected: str):
        assert fingerprint(sql).hex == expected
        assert fingerprint(sql, ignore_aliases=False, include_schema=False, full_relname=False).hex == expected

    def test_parse_mode(self):
        with pytest.raises(PgQueryError):
            fingerprint("a + 1")
        assert fingerprint("a + 1", mode=ParseMode.PLPGSQL_EXPR) == fingerprint("a + 2", mode=ParseMode.PLPGSQL_EXPR)

    def test_string_settings(self):
        sql = r"SELECT 'a\'b' FROM t"
        with pytest.raises(PgQueryError):
            fingerprint(sql)
        assert fingerprint(sql, standard_conforming_strings=False) == fingerprint("SELECT 'x' FROM t")
