from __future__ import annotations

from postgast import ObjectRef, StatementDependencies, parse, statement_dependencies


def deps_of(sql: str) -> StatementDependencies:
    (result,) = statement_dependencies(parse(sql))
    return result


def ref(name: str) -> ObjectRef:
    schema, _, base = name.rpartition(".")
    return ObjectRef(schema or None, base)


class TestRelations:
    def test_view_over_views(self):
        result = deps_of("CREATE VIEW s.v2 AS SELECT * FROM s.v1 JOIN t USING (id)")
        assert result.relations == (ref("s.v1"), ref("t"))
        assert result.node_name == "view_stmt"

    def test_cte_is_not_a_relation(self):
        result = deps_of("CREATE VIEW v AS WITH c AS (SELECT 1) SELECT * FROM c JOIN public.users ON true")
        assert result.relations == (ref("public.users"),)

    def test_qualified_name_is_not_a_cte(self):
        result = deps_of("CREATE VIEW v AS WITH c AS (SELECT 1) SELECT * FROM s.c")
        assert result.relations == (ref("s.c"),)

    def test_recursive_view(self):
        result = deps_of("CREATE RECURSIVE VIEW r (n) AS SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 10")
        assert result.relations == ()

    def test_created_table_is_not_a_dependency(self):
        result = deps_of("CREATE TABLE s.t (id int, parent int REFERENCES s.t, o int REFERENCES s.other)")
        assert result.relations == (ref("s.other"),)

    def test_materialized_view(self):
        assert deps_of("CREATE MATERIALIZED VIEW m AS SELECT * FROM t").relations == (ref("t"),)

    def test_partition_parent(self):
        assert deps_of("CREATE TABLE c PARTITION OF p FOR VALUES IN (1)").relations == (ref("p"),)

    def test_alter_table_target(self):
        assert deps_of("ALTER TABLE t ADD COLUMN x int").relations == (ref("t"),)

    def test_duplicates_removed(self):
        assert deps_of("CREATE VIEW v AS SELECT * FROM t a JOIN t b ON true").relations == (ref("t"),)

    def test_sequence_in_nextval(self):
        result = deps_of("CREATE TABLE t (id int DEFAULT nextval('public.\"MySeq\"'), n int DEFAULT nextval('s2'))")
        assert result.relations == (ref("public.MySeq"), ref("s2"))

    def test_sequence_in_nextval_regclass(self):
        assert deps_of("CREATE TABLE t (id int DEFAULT nextval('s.seq'::regclass))").relations == (ref("s.seq"),)

    def test_created_sequence_is_not_a_dependency(self):
        assert deps_of("CREATE SEQUENCE s.seq OWNED BY s.t.id").relations == ()


class TestFunctions:
    def test_function_calls(self):
        result = deps_of("CREATE VIEW v AS SELECT s.f(x), extract(year FROM now()) FROM t")
        assert result.functions == (ref("s.f"), ref("now"))

    def test_trigger_function(self):
        result = deps_of("CREATE TRIGGER tr BEFORE INSERT ON s.t FOR EACH ROW EXECUTE FUNCTION s.trg()")
        assert result.relations == (ref("s.t"),)
        assert result.functions == (ref("s.trg"),)

    def test_default_function(self):
        assert deps_of("ALTER TABLE t ADD COLUMN u uuid DEFAULT gen_random_uuid()").functions == (
            ref("gen_random_uuid"),
        )

    def test_created_function_is_not_a_dependency(self):
        sql = "CREATE FUNCTION fact(n int) RETURNS int LANGUAGE sql AS 'SELECT CASE WHEN n < 2 THEN 1 ELSE n * fact(n - 1) END'"
        assert deps_of(sql).functions == ()


class TestFunctionBodies:
    def test_begin_atomic_body(self):
        result = deps_of("CREATE FUNCTION f() RETURNS int LANGUAGE sql BEGIN ATOMIC SELECT g(x) FROM t; END")
        assert result.relations == (ref("t"),)
        assert result.functions == (ref("g"),)
        assert result.notes == ()

    def test_string_body(self):
        sql = "CREATE FUNCTION f() RETURNS SETOF s.t LANGUAGE sql AS $$ SELECT * FROM s.t; SELECT g(1) $$"
        result = deps_of(sql)
        assert result.relations == (ref("s.t"),)
        assert result.functions == (ref("g"),)
        assert result.types == (ref("s.t"),)

    def test_plpgsql_body_is_not_read(self):
        result = deps_of("CREATE FUNCTION f() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN PERFORM g(); END $$")
        assert result.functions == ()
        assert result.notes == ("The function body is in language plpgsql. postgast does not read it.",)

    def test_body_with_syntax_error(self):
        result = deps_of("CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'SELEC 1'")
        assert result.notes == ("postgast cannot parse the SQL function body.",)


class TestTypes:
    def test_column_types(self):
        result = deps_of("CREATE TABLE t (a text, b int, c bigserial, d mood, e s.money_t[], f numeric(10, 2))")
        assert result.types == (ref("mood"), ref("s.money_t"))

    def test_cast(self):
        assert deps_of("CREATE VIEW v AS SELECT x::my_t, y::text FROM t").types == (ref("my_t"),)

    def test_parameter_and_return_types(self):
        sql = "CREATE FUNCTION f(a s.in_t, b int) RETURNS s.out_t LANGUAGE sql AS 'SELECT NULL::s.out_t'"
        assert set(deps_of(sql).types) == {ref("s.in_t"), ref("s.out_t")}

    def test_type_reference_is_a_relation(self):
        result = deps_of("CREATE FUNCTION f(a s.t.id%TYPE) RETURNS int LANGUAGE sql AS 'SELECT 1'")
        assert result.relations == (ref("s.t"),)
        assert result.types == ()

    def test_created_composite_type(self):
        result = deps_of("CREATE TYPE s.pair AS (a int, b s.other_t)")
        assert result.relations == ()
        assert result.types == (ref("s.other_t"),)

    def test_created_domain(self):
        assert deps_of("CREATE DOMAIN s.d AS s.base_t CHECK (VALUE > 0)").types == (ref("s.base_t"),)


class TestStatements:
    def test_one_result_per_statement(self):
        results = statement_dependencies(parse("CREATE VIEW a AS SELECT 1; CREATE VIEW b AS SELECT * FROM a"))
        assert [r.relations for r in results] == [(), (ref("a"),)]

    def test_drop_has_no_dependencies(self):
        assert deps_of("DROP VIEW v") == StatementDependencies("drop_stmt", (), (), (), ())
