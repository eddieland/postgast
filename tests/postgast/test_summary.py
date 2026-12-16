from postgast import summary
from postgast.pg_query_pb2 import SummaryResult

from .conftest import assert_pg_query_error


class TestSummary:
    def test_cte_reference_is_not_a_table(self):
        result = summary("WITH c AS (SELECT 1) SELECT * FROM c JOIN public.users u ON true")
        assert [(t.schema_name, t.table_name) for t in result.tables] == [("public", "users")]
        assert list(result.cte_names) == ["c"]
        assert dict(result.aliases) == {"u": "public.users"}

    def test_insert_select_contexts(self):
        result = summary("INSERT INTO a SELECT * FROM b")
        contexts = {t.table_name: t.context for t in result.tables}
        assert contexts == {"a": SummaryResult.Context.DML, "b": SummaryResult.Context.Select}

    def test_alter_table_context(self):
        result = summary("ALTER TABLE t ADD COLUMN x int")
        assert [(t.table_name, t.context) for t in result.tables] == [("t", SummaryResult.Context.DDL)]

    def test_filter_columns(self):
        result = summary("SELECT * FROM x WHERE x.y = 1 AND z = 2")
        assert sorted((c.table_name, c.column) for c in result.filter_columns) == [("", "z"), ("x", "y")]

    def test_functions(self):
        result = summary("SELECT count(*) FROM t")
        assert [(f.function_name, f.context) for f in result.functions] == [("count", SummaryResult.Context.Call)]

    def test_statement_types(self):
        result = summary("SELECT 1; DROP TABLE t")
        assert list(result.statement_types) == ["SelectStmt", "DropStmt"]

    def test_truncated_query(self):
        sql = "SELECT a, b, c, d, e, f FROM xyz WHERE a = b"
        assert summary(sql, truncate_limit=40).truncated_query == "SELECT ... FROM xyz WHERE a = b"

    def test_default_limit_does_not_truncate(self):
        assert summary("SELECT a, b, c, d, e, f FROM xyz WHERE a = b").truncated_query == ""

    def test_invalid_sql_raises_pg_query_error(self):
        assert_pg_query_error(summary, "SELECT FROM WHERE")

    def test_repeated_calls(self):
        for _ in range(500):
            assert len(summary("SELECT * FROM t").tables) == 1
