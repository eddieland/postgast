from __future__ import annotations

import pytest

from postgast import (
    FunctionIdentity,
    IndexIdentity,
    MatviewIdentity,
    ParseResult,
    PolicyIdentity,
    SchemaIdentity,
    SequenceIdentity,
    TriggerIdentity,
    ViewIdentity,
    ensure_if_exists,
    ensure_if_not_exists,
    ensure_or_replace,
    extract_columns,
    extract_function_identity,
    extract_functions,
    extract_index_identity,
    extract_matview_identity,
    extract_policy_identity,
    extract_schema_identity,
    extract_sequence_identity,
    extract_tables,
    extract_trigger_identity,
    extract_view_identity,
    find_nodes,
    parse,
    set_if_exists,
    set_if_not_exists,
    set_or_replace,
)
from postgast.errors import PgQueryError
from postgast.pg_query_pb2 import ColumnRef, RangeVar


class TestFindNodes:
    def test_finds_matching_nodes(self):
        result = parse("SELECT * FROM users JOIN orders ON users.id = orders.user_id")
        nodes = list(find_nodes(result, RangeVar))
        assert len(nodes) == 2

        relnames = [n.relname for n in nodes]
        assert relnames == ["users", "orders"]

    def test_empty_result_for_no_matches(self):
        result = parse("SELECT 1")
        nodes = list(find_nodes(result, RangeVar))
        assert nodes == []

    def test_works_on_subtrees(self):
        result = parse("SELECT a, b FROM t")
        select_stmt = result.stmts[0].stmt.select_stmt
        nodes = list(find_nodes(select_stmt, ColumnRef))
        assert len(nodes) == 2

    def test_lazy_evaluation(self):
        result = parse("SELECT a, b, c FROM t")
        gen = find_nodes(result, ColumnRef)
        first = next(gen)
        assert isinstance(first, ColumnRef)
        # Generator is not exhausted — remaining items still available
        remaining = list(gen)
        assert len(remaining) >= 1


class TestExtractTables:
    def test_simple_table(self, users_tree: ParseResult):
        assert list(extract_tables(users_tree)) == ["users"]

    def test_schema_qualified(self):
        result = parse("SELECT * FROM public.users")
        assert list(extract_tables(result)) == ["public.users"]

    def test_joins(self):
        result = parse("SELECT * FROM orders JOIN customers ON orders.id = customers.order_id")
        assert list(extract_tables(result)) == ["orders", "customers"]

    def test_subquery(self):
        result = parse("SELECT * FROM (SELECT * FROM users) AS sub")
        assert list(extract_tables(result)) == ["users"]

    def test_dml_targets(self):
        result = parse("INSERT INTO logs SELECT * FROM events")
        assert list(extract_tables(result)) == ["logs", "events"]

    def test_duplicate_references(self):
        result = parse("SELECT * FROM t1 JOIN t1 ON t1.a = t1.b")
        assert list(extract_tables(result)) == ["t1", "t1"]


class TestExtractColumns:
    def test_simple_columns(self):
        assert list(extract_columns(parse("SELECT name, age FROM users"))) == ["name", "age"]

    def test_table_qualified(self):
        result = parse("SELECT u.name FROM users u")
        assert list(extract_columns(result)) == ["u.name"]

    def test_star(self, users_tree: ParseResult):
        assert list(extract_columns(users_tree)) == ["*"]

    def test_qualified_star(self):
        result = parse("SELECT u.* FROM users u")
        assert list(extract_columns(result)) == ["u.*"]

    def test_where_clause_columns(self):
        result = parse("SELECT name FROM users WHERE age > 18")
        columns = list(extract_columns(result))
        assert "name" in columns
        assert "age" in columns


class TestExtractFunctions:
    def test_simple_call(self):
        result = parse("SELECT count(*) FROM users")
        assert list(extract_functions(result)) == ["count"]

    def test_multiple_calls(self):
        result = parse("SELECT lower(name), upper(city) FROM users")
        assert list(extract_functions(result)) == ["lower", "upper"]

    def test_schema_qualified(self):
        result = parse("SELECT pg_catalog.now()")
        assert list(extract_functions(result)) == ["pg_catalog.now"]

    def test_nested_calls(self):
        result = parse("SELECT upper(lower(name)) FROM users")
        funcs = list(extract_functions(result))
        assert "upper" in funcs
        assert "lower" in funcs


class TestHelpersOnSubtree:
    def test_extract_tables_on_subtree(self, users_tree: ParseResult):
        select_stmt = users_tree.stmts[0].stmt.select_stmt
        assert list(extract_tables(select_stmt)) == ["users"]

    def test_extract_columns_on_subtree(self):
        result = parse("SELECT a, b FROM t")
        select_stmt = result.stmts[0].stmt.select_stmt
        assert list(extract_columns(select_stmt)) == ["a", "b"]

    def test_extract_functions_on_subtree(self):
        result = parse("SELECT count(*) FROM t")
        select_stmt = result.stmts[0].stmt.select_stmt
        assert list(extract_functions(select_stmt)) == ["count"]


class TestSetOrReplace:
    def test_create_function(self):
        tree = parse("CREATE FUNCTION add(a int, b int) RETURNS int LANGUAGE sql AS $$ SELECT a + b $$")
        assert set_or_replace(tree) == 1
        # Verify the flag was actually set on the AST node
        from postgast import walk

        for _field, node in walk(tree):
            if type(node).DESCRIPTOR.name == "CreateFunctionStmt":
                from postgast.pg_query_pb2 import CreateFunctionStmt

                assert isinstance(node, CreateFunctionStmt)
                assert node.replace is True

    def test_create_procedure(self):
        tree = parse("CREATE PROCEDURE do_nothing() LANGUAGE sql AS $$ SELECT 1 $$")
        assert set_or_replace(tree) == 1

    def test_create_trigger(self):
        tree = parse("CREATE TRIGGER my_trig BEFORE INSERT ON t FOR EACH ROW EXECUTE FUNCTION fn()")
        assert set_or_replace(tree) == 1

    def test_create_view(self):
        tree = parse("CREATE VIEW v AS SELECT 1")
        assert set_or_replace(tree) == 1

    def test_already_or_replace(self):
        tree = parse("CREATE OR REPLACE FUNCTION add(a int, b int) RETURNS int LANGUAGE sql AS $$ SELECT a + b $$")
        assert set_or_replace(tree) == 0

    def test_no_eligible_stmts(self):
        tree = parse("SELECT 1; CREATE TABLE t (id int)")
        assert set_or_replace(tree) == 0

    def test_multi_statement(self):
        sql = "CREATE FUNCTION f1() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$; CREATE VIEW v AS SELECT 1"
        tree = parse(sql)
        assert set_or_replace(tree) == 2

    def test_mixed_statements(self):
        sql = "CREATE TABLE t (id int); CREATE FUNCTION f1() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$; SELECT 1"
        tree = parse(sql)
        assert set_or_replace(tree) == 1


class TestEnsureOrReplace:
    def test_function(self):
        result = ensure_or_replace("CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$")
        assert "OR REPLACE" in result

    def test_procedure(self):
        result = ensure_or_replace("CREATE PROCEDURE p() LANGUAGE sql AS $$ SELECT 1 $$")
        assert "OR REPLACE" in result

    def test_trigger(self):
        result = ensure_or_replace("CREATE TRIGGER t BEFORE INSERT ON tbl FOR EACH ROW EXECUTE FUNCTION fn()")
        assert "OR REPLACE" in result

    def test_view(self):
        result = ensure_or_replace("CREATE VIEW v AS SELECT 1")
        assert "OR REPLACE" in result

    def test_idempotency(self):
        sql = "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$"
        first = ensure_or_replace(sql)
        second = ensure_or_replace(first)
        assert first == second

    def test_invalid_sql_raises(self):
        with pytest.raises(PgQueryError):
            ensure_or_replace("NOT VALID SQL !!!")


class TestExtractFunctionIdentity:
    def test_schema_qualified(self):
        tree = parse(
            "CREATE FUNCTION public.add(a integer, b integer) RETURNS integer AS $$ SELECT a + b $$ LANGUAGE sql"
        )
        result = extract_function_identity(tree)
        assert result == FunctionIdentity(schema="public", name="add")

    def test_unqualified(self):
        tree = parse("CREATE FUNCTION my_func() RETURNS void AS $$ $$ LANGUAGE sql")
        result = extract_function_identity(tree)
        assert result == FunctionIdentity(schema=None, name="my_func")

    def test_or_replace(self):
        tree = parse("CREATE OR REPLACE FUNCTION myschema.do_stuff() RETURNS void AS $$ $$ LANGUAGE sql")
        result = extract_function_identity(tree)
        assert result == FunctionIdentity(schema="myschema", name="do_stuff")

    def test_procedure_skipped(self):
        tree = parse("CREATE PROCEDURE public.my_proc() LANGUAGE sql AS $$ $$ ")
        assert extract_function_identity(tree) is None

    def test_no_match(self):
        tree = parse("SELECT 1")
        assert extract_function_identity(tree) is None

    def test_comments_before_name(self):
        tree = parse(
            "CREATE FUNCTION /* comment */ public.add(a int, b int) RETURNS int AS $$ SELECT a + b $$ LANGUAGE sql"
        )
        result = extract_function_identity(tree)
        assert result == FunctionIdentity(schema="public", name="add")


class TestExtractTriggerIdentity:
    def test_schema_qualified_table(self):
        tree = parse("CREATE TRIGGER my_trg AFTER INSERT ON public.orders FOR EACH ROW EXECUTE FUNCTION notify()")
        result = extract_trigger_identity(tree)
        assert result == TriggerIdentity(trigger="my_trg", schema="public", table="orders")

    def test_unqualified_table(self):
        tree = parse("CREATE TRIGGER audit_trg BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION audit()")
        result = extract_trigger_identity(tree)
        assert result == TriggerIdentity(trigger="audit_trg", schema=None, table="users")

    def test_or_replace(self):
        tree = parse(
            "CREATE OR REPLACE TRIGGER my_trg AFTER INSERT ON myschema.events FOR EACH ROW EXECUTE FUNCTION log_event()"
        )
        result = extract_trigger_identity(tree)
        assert result == TriggerIdentity(trigger="my_trg", schema="myschema", table="events")

    def test_no_match(self):
        tree = parse("SELECT 1")
        assert extract_trigger_identity(tree) is None


class TestIdentityTupleUnpacking:
    def test_unpack_function_identity(self):
        tree = parse("CREATE FUNCTION public.add() RETURNS void AS $$ $$ LANGUAGE sql")
        result = extract_function_identity(tree)
        assert result is not None
        schema, name = result
        assert schema == "public"
        assert name == "add"

    def test_unpack_trigger_identity(self):
        tree = parse("CREATE TRIGGER t AFTER INSERT ON public.orders FOR EACH ROW EXECUTE FUNCTION f()")
        result = extract_trigger_identity(tree)
        assert result is not None
        trigger, schema, table = result
        assert trigger == "t"
        assert schema == "public"
        assert table == "orders"


class TestSetIfNotExists:
    def test_create_table(self):
        tree = parse("CREATE TABLE t (id int)")
        assert set_if_not_exists(tree) == 1

    def test_create_index(self):
        tree = parse("CREATE INDEX idx ON t (col)")
        assert set_if_not_exists(tree) == 1

    def test_create_sequence(self):
        tree = parse("CREATE SEQUENCE my_seq")
        assert set_if_not_exists(tree) == 1

    def test_create_schema(self):
        tree = parse("CREATE SCHEMA myschema")
        assert set_if_not_exists(tree) == 1

    def test_create_extension(self):
        tree = parse("CREATE EXTENSION hstore")
        assert set_if_not_exists(tree) == 1

    def test_already_if_not_exists(self):
        tree = parse("CREATE TABLE IF NOT EXISTS t (id int)")
        assert set_if_not_exists(tree) == 0

    def test_no_eligible_stmts(self):
        tree = parse("SELECT 1; CREATE FUNCTION f() RETURNS void LANGUAGE sql AS $$ $$")
        assert set_if_not_exists(tree) == 0

    def test_multi_statement(self):
        sql = "CREATE TABLE t1 (id int); CREATE TABLE t2 (id int)"
        tree = parse(sql)
        assert set_if_not_exists(tree) == 2

    def test_mixed_statements(self):
        sql = "CREATE TABLE t (id int); CREATE VIEW v AS SELECT 1; SELECT 1"
        tree = parse(sql)
        assert set_if_not_exists(tree) == 1


class TestEnsureIfNotExists:
    def test_create_table(self):
        result = ensure_if_not_exists("CREATE TABLE t (id int)")
        assert "IF NOT EXISTS" in result

    def test_create_index(self):
        result = ensure_if_not_exists("CREATE INDEX idx ON t (col)")
        assert "IF NOT EXISTS" in result

    def test_create_sequence(self):
        result = ensure_if_not_exists("CREATE SEQUENCE my_seq")
        assert "IF NOT EXISTS" in result

    def test_create_schema(self):
        result = ensure_if_not_exists("CREATE SCHEMA myschema")
        assert "IF NOT EXISTS" in result

    def test_create_extension(self):
        result = ensure_if_not_exists("CREATE EXTENSION hstore")
        assert "IF NOT EXISTS" in result

    def test_idempotency(self):
        sql = "CREATE TABLE t (id int)"
        first = ensure_if_not_exists(sql)
        second = ensure_if_not_exists(first)
        assert first == second

    def test_invalid_sql_raises(self):
        with pytest.raises(PgQueryError):
            ensure_if_not_exists("NOT VALID SQL !!!")


class TestSetIfExists:
    def test_drop_table(self):
        tree = parse("DROP TABLE t")
        assert set_if_exists(tree) == 1

    def test_drop_view(self):
        tree = parse("DROP VIEW v")
        assert set_if_exists(tree) == 1

    def test_drop_index(self):
        tree = parse("DROP INDEX idx")
        assert set_if_exists(tree) == 1

    def test_drop_function(self):
        tree = parse("DROP FUNCTION f()")
        assert set_if_exists(tree) == 1

    def test_drop_sequence(self):
        tree = parse("DROP SEQUENCE my_seq")
        assert set_if_exists(tree) == 1

    def test_drop_schema(self):
        tree = parse("DROP SCHEMA myschema")
        assert set_if_exists(tree) == 1

    def test_drop_type(self):
        tree = parse("DROP TYPE my_type")
        assert set_if_exists(tree) == 1

    def test_already_if_exists(self):
        tree = parse("DROP TABLE IF EXISTS t")
        assert set_if_exists(tree) == 0

    def test_no_eligible_stmts(self):
        tree = parse("SELECT 1")
        assert set_if_exists(tree) == 0

    def test_multi_statement(self):
        sql = "DROP TABLE t1; DROP TABLE t2"
        tree = parse(sql)
        assert set_if_exists(tree) == 2


class TestEnsureIfExists:
    def test_drop_table(self):
        result = ensure_if_exists("DROP TABLE t")
        assert "IF EXISTS" in result

    def test_drop_view(self):
        result = ensure_if_exists("DROP VIEW v")
        assert "IF EXISTS" in result

    def test_drop_function(self):
        result = ensure_if_exists("DROP FUNCTION f()")
        assert "IF EXISTS" in result

    def test_drop_index(self):
        result = ensure_if_exists("DROP INDEX idx")
        assert "IF EXISTS" in result

    def test_drop_schema(self):
        result = ensure_if_exists("DROP SCHEMA myschema")
        assert "IF EXISTS" in result

    def test_idempotency(self):
        sql = "DROP TABLE t"
        first = ensure_if_exists(sql)
        second = ensure_if_exists(first)
        assert first == second

    def test_invalid_sql_raises(self):
        with pytest.raises(PgQueryError):
            ensure_if_exists("NOT VALID SQL !!!")


class TestExtractViewIdentity:
    def test_schema_qualified(self):
        tree = parse("CREATE VIEW public.active_users AS SELECT id FROM users WHERE active")
        result = extract_view_identity(tree)
        assert result == ViewIdentity(schema="public", name="active_users")

    def test_unqualified(self):
        tree = parse("CREATE VIEW active_users AS SELECT 1")
        result = extract_view_identity(tree)
        assert result == ViewIdentity(schema=None, name="active_users")

    def test_or_replace(self):
        tree = parse("CREATE OR REPLACE VIEW v AS SELECT 1")
        result = extract_view_identity(tree)
        assert result == ViewIdentity(schema=None, name="v")

    def test_no_match(self):
        tree = parse("SELECT 1")
        assert extract_view_identity(tree) is None

    def test_returns_first_when_multiple(self):
        tree = parse("CREATE VIEW v1 AS SELECT 1; CREATE VIEW v2 AS SELECT 2")
        result = extract_view_identity(tree)
        assert result == ViewIdentity(schema=None, name="v1")


class TestExtractMatviewIdentity:
    def test_schema_qualified(self):
        tree = parse("CREATE MATERIALIZED VIEW reports.daily AS SELECT 1")
        assert extract_matview_identity(tree) == MatviewIdentity(schema="reports", name="daily")

    def test_unqualified_with_options(self):
        tree = parse("CREATE MATERIALIZED VIEW IF NOT EXISTS daily AS SELECT 1 WITH NO DATA")
        assert extract_matview_identity(tree) == MatviewIdentity(schema=None, name="daily")

    def test_create_table_as_does_not_match(self):
        assert extract_matview_identity(parse("CREATE TABLE t AS SELECT 1")) is None

    def test_view_does_not_match(self):
        assert extract_matview_identity(parse("CREATE VIEW v AS SELECT 1")) is None

    def test_returns_first_when_multiple(self):
        tree = parse(
            "CREATE TABLE t AS SELECT 1; CREATE MATERIALIZED VIEW m1 AS SELECT 1; CREATE MATERIALIZED VIEW m2 AS SELECT 2"
        )
        assert extract_matview_identity(tree) == MatviewIdentity(schema=None, name="m1")


class TestExtractPolicyIdentity:
    def test_schema_qualified(self):
        tree = parse("CREATE POLICY own_rows ON app.orders USING (owner = current_user)")
        assert extract_policy_identity(tree) == PolicyIdentity(policy="own_rows", schema="app", table="orders")

    def test_unqualified_with_options(self):
        tree = parse("CREATE POLICY p ON orders AS RESTRICTIVE FOR SELECT TO reader USING (true)")
        assert extract_policy_identity(tree) == PolicyIdentity(policy="p", schema=None, table="orders")

    def test_no_match(self):
        assert extract_policy_identity(parse("ALTER POLICY p ON orders USING (false)")) is None


class TestExtractIndexIdentity:
    def test_schema_qualified(self):
        tree = parse("CREATE INDEX idx_users_email ON public.users(email)")
        result = extract_index_identity(tree)
        assert result == IndexIdentity(schema="public", name="idx_users_email")

    def test_unqualified(self):
        tree = parse("CREATE INDEX idx_name ON orders(total)")
        result = extract_index_identity(tree)
        assert result == IndexIdentity(schema=None, name="idx_name")

    def test_no_match(self):
        tree = parse("SELECT 1")
        assert extract_index_identity(tree) is None


class TestExtractSequenceIdentity:
    def test_schema_qualified(self):
        tree = parse("CREATE SEQUENCE public.order_id_seq")
        result = extract_sequence_identity(tree)
        assert result == SequenceIdentity(schema="public", name="order_id_seq")

    def test_unqualified(self):
        tree = parse("CREATE SEQUENCE order_id_seq")
        result = extract_sequence_identity(tree)
        assert result == SequenceIdentity(schema=None, name="order_id_seq")

    def test_no_match(self):
        tree = parse("SELECT 1")
        assert extract_sequence_identity(tree) is None


class TestExtractSchemaIdentity:
    def test_plain_schema(self):
        tree = parse("CREATE SCHEMA analytics")
        result = extract_schema_identity(tree)
        assert result == SchemaIdentity(name="analytics")

    def test_if_not_exists(self):
        tree = parse("CREATE SCHEMA IF NOT EXISTS analytics")
        assert extract_schema_identity(tree) == SchemaIdentity(name="analytics")

    def test_authorization_role(self):
        tree = parse("CREATE SCHEMA AUTHORIZATION bob")
        assert extract_schema_identity(tree) == SchemaIdentity(name="bob")

    def test_authorization_current_user(self):
        tree = parse("CREATE SCHEMA AUTHORIZATION CURRENT_USER")
        assert extract_schema_identity(tree) is None

    def test_authorization_session_user(self):
        tree = parse("CREATE SCHEMA AUTHORIZATION SESSION_USER")
        assert extract_schema_identity(tree) is None

    def test_no_match(self):
        tree = parse("SELECT 1")
        assert extract_schema_identity(tree) is None
