import pytest

from postgast import normalize

from .conftest import assert_pg_query_error


class TestNormalize:
    def test_simple_constant(self):
        result = normalize("SELECT * FROM t WHERE id = 42")
        assert result == "SELECT * FROM t WHERE id = $1"

    def test_multiple_constants(self):
        result = normalize("SELECT * FROM t WHERE id = 42 AND name = 'foo'")
        assert "$1" in result
        assert "$2" in result
        assert "42" not in result
        assert "'foo'" not in result

    def test_no_constants(self):
        result = normalize("SELECT * FROM t")
        assert result == "SELECT * FROM t"

    def test_invalid_sql_raises_pg_query_error(self):
        assert_pg_query_error(normalize, "SELEC * FROM t", check_cursorpos=True)


class TestNormalizeUtilityOnly:
    @pytest.mark.parametrize(
        ("sql", "expected"),
        [
            ("CREATE ROLE bob PASSWORD 'secret'", "CREATE ROLE bob PASSWORD $1"),
            ("ALTER ROLE bob WITH PASSWORD 'secret'", "ALTER ROLE bob WITH PASSWORD $1"),
            (
                "CREATE SUBSCRIPTION s CONNECTION 'host=db password=secret' PUBLICATION p",
                "CREATE SUBSCRIPTION s CONNECTION $1 PUBLICATION p",
            ),
            (
                "CREATE USER MAPPING FOR bob SERVER srv OPTIONS (user 'bob', password 'secret')",
                "CREATE USER MAPPING FOR bob SERVER srv OPTIONS (user $1, password $2)",
            ),
            ("NOTIFY chan, 'payload'", "NOTIFY chan, $1"),
        ],
    )
    def test_replaces_secrets_in_utility_statements(self, sql: str, expected: str):
        assert normalize(sql, utility_only=True) == expected

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM t WHERE a = 1 AND b = 'x'",
            "INSERT INTO t VALUES (1, 'x')",
            "UPDATE t SET a = 1 WHERE b = 2",
            "DELETE FROM t WHERE a = 1",
            "SET search_path = foo",
            "COPY t FROM '/tmp/file'",
            "CREATE TABLE t (a int DEFAULT 5)",
        ],
    )
    def test_leaves_other_statements_unchanged(self, sql: str):
        assert normalize(sql, utility_only=True) == sql

    def test_mixed_statements(self):
        sql = "CREATE USER u WITH PASSWORD 'p'; SELECT 1"
        assert normalize(sql, utility_only=True) == "CREATE USER u WITH PASSWORD $1; SELECT 1"
        assert normalize(sql) == "CREATE USER u WITH PASSWORD $1; SELECT $2"

    def test_default_is_unchanged(self):
        sql = "SELECT * FROM t WHERE id = 42"
        assert normalize(sql) == normalize(sql, utility_only=False) == "SELECT * FROM t WHERE id = $1"

    def test_invalid_sql_raises_pg_query_error(self):
        assert_pg_query_error(_normalize_utility, "SELEC * FROM t", check_cursorpos=True)


def _normalize_utility(sql: str) -> str:
    return normalize(sql, utility_only=True)
