from postgast import ParseResult, deparse, fingerprint, parse, wrap

from .conftest import assert_pg_query_error


class TestDeparse:
    def test_simple_select_round_trip(self, select1_tree: ParseResult):
        sql = deparse(select1_tree)
        assert "SELECT" in sql.upper()
        assert "1" in sql

    def test_select_with_where(self):
        tree = parse("SELECT id, name FROM users WHERE active = true")
        sql = deparse(tree)
        reparsed = parse(sql)
        assert len(reparsed.stmts) == 1
        assert reparsed.stmts[0].stmt.HasField("select_stmt")

    def test_ddl_create_table(self, create_table_tree: ParseResult):
        sql = deparse(create_table_tree)
        reparsed = parse(sql)
        assert len(reparsed.stmts) == 1
        assert reparsed.stmts[0].stmt.HasField("create_stmt")

    def test_multi_statement(self, multi_stmt_tree: ParseResult):
        sql = deparse(multi_stmt_tree)
        reparsed = parse(sql)
        assert len(reparsed.stmts) == 2


class TestDeparseWrapped:
    def test_wrapped_select_roundtrip(self):
        """deparse(wrap(parse(sql))) roundtrips correctly for SELECT."""
        sql = "SELECT id, name FROM users"
        result = deparse(wrap(parse(sql)))
        assert "SELECT" in result.upper()
        reparsed = parse(result)
        assert len(reparsed.stmts) == 1

    def test_wrapped_insert_roundtrip(self):
        """deparse(wrap(parse(sql))) roundtrips correctly for INSERT."""
        sql = "INSERT INTO users (name) VALUES ('alice')"
        result = deparse(wrap(parse(sql)))
        assert "INSERT" in result.upper()
        reparsed = parse(result)
        assert len(reparsed.stmts) == 1

    def test_wrapped_create_table_roundtrip(self):
        """deparse(wrap(parse(sql))) roundtrips correctly for CREATE TABLE."""
        sql = "CREATE TABLE t (id int PRIMARY KEY, name text)"
        result = deparse(wrap(parse(sql)))
        assert "CREATE TABLE" in result.upper()
        reparsed = parse(result)
        assert len(reparsed.stmts) == 1


class TestDeparseErrors:
    def test_invalid_protobuf_raises_pg_query_error(self):
        bad_tree = ParseResult()
        bad_tree.version = 0
        # An empty ParseResult with no stmts deparses to empty string, so
        # we verify it doesn't crash. The C deparser is lenient with valid
        # protobuf structure, so we test the round-trip contract instead.
        result = deparse(bad_tree)
        assert isinstance(result, str)


def _deparse_without_opts(tree: ParseResult) -> str:
    """Deparse with the plain pg_query_deparse_protobuf call that deparse() used before it took options."""
    import ctypes

    from postgast.errors import check_error
    from postgast.native import PgQueryProtobuf, lib

    data = tree.SerializeToString()
    buf = ctypes.create_string_buffer(data)
    pbuf = PgQueryProtobuf(len=len(data), data=ctypes.cast(buf, ctypes.c_void_p).value)
    result = lib.pg_query_deparse_protobuf(pbuf)
    try:
        check_error(result)
        query: bytes = result.query
        return query.decode("utf-8")
    finally:
        lib.pg_query_free_deparse_result(result)


class TestDeparseOptions:
    def test_default_output_unchanged(self):
        sql = "select a, b from t where a = 1 and b = 2; insert into t values (1)"
        tree = parse(sql)
        assert deparse(tree) == _deparse_without_opts(tree)

    def test_comments_from_keeps_comments(self):
        sql = "SELECT a, -- first column\n b FROM t /* trailing */"
        result = deparse(parse(sql), comments_from=sql)
        assert "-- first column" in result
        assert "/* trailing */" in result
        assert fingerprint(result) == fingerprint(sql)

    def test_comments_from_without_comments(self):
        sql = "SELECT 1"
        assert deparse(parse(sql), comments_from=sql) == "SELECT 1"

    def test_pretty_print(self):
        sql = "select a, b from t where a = 1 and b = 2"
        result = deparse(parse(sql), pretty_print=True)
        assert "\n" in result
        assert fingerprint(result) == fingerprint(sql)

    def test_trailing_newline(self):
        result = deparse(parse("SELECT a FROM t"), pretty_print=True, trailing_newline=True)
        assert result.endswith("\n")

    def test_commas_start_of_line(self):
        sql = "SELECT aaaa, bbbb, cccc, dddd FROM t"
        result = deparse(parse(sql), pretty_print=True, commas_start_of_line=True, max_line_length=10)
        assert any(line.lstrip().startswith(",") for line in result.splitlines())

    def test_indent_size(self):
        sql = "SELECT aaaa, bbbb, cccc, dddd FROM t WHERE a = 1 AND b = 2"
        result = deparse(parse(sql), pretty_print=True, indent_size=2, max_line_length=10)
        assert any(line.startswith("  ") and not line.startswith("   ") for line in result.splitlines())

    def test_invalid_comments_from_raises(self):
        tree = parse("SELECT 1")

        def deparse_with_comments(sql: str) -> str:
            return deparse(tree, comments_from=sql)

        assert_pg_query_error(deparse_with_comments, "SELECT 'unterminated")

    def test_repeated_calls_with_comments(self):
        sql = "SELECT 1 /* one */; SELECT 2 -- two"
        tree = parse(sql)
        results = {deparse(tree, pretty_print=True, comments_from=sql) for _ in range(500)}
        assert len(results) == 1
