from __future__ import annotations

from typing import Final

import pytest

from postgast import LockMode, RelationLock, StatementLocks, parse, statement_locks

AE: Final = LockMode.ACCESS_EXCLUSIVE
SUE: Final = LockMode.SHARE_UPDATE_EXCLUSIVE
SRE: Final = LockMode.SHARE_ROW_EXCLUSIVE


def locks_of(sql: str) -> StatementLocks:
    (result,) = statement_locks(parse(sql))
    return result


def facts(sql: str) -> list[tuple[str | None, str, LockMode, bool | None, bool | None]]:
    return [(r.schema, r.name, r.mode, r.rewrite, r.scan) for r in locks_of(sql).relations]


def only(sql: str) -> RelationLock:
    (relation,) = locks_of(sql).relations
    return relation


class TestLockMode:
    def test_order_follows_postgres(self):
        assert LockMode.ACCESS_SHARE < LockMode.SHARE_UPDATE_EXCLUSIVE < LockMode.SHARE < AE
        assert int(AE) == 8

    def test_label(self):
        assert AE.label == "ACCESS EXCLUSIVE"
        assert LockMode.SHARE.label == "SHARE"

    def test_blocks(self):
        assert AE.blocks_reads
        assert AE.blocks_writes
        assert not LockMode.EXCLUSIVE.blocks_reads
        assert LockMode.SHARE.blocks_writes
        assert not SUE.blocks_writes


class TestStatementLocks:
    def test_one_result_per_statement(self):
        results = statement_locks(parse("CREATE INDEX i ON t (x); SELECT 1"))
        assert [r.node_name for r in results] == ["index_stmt", "select_stmt"]

    def test_unknown_statement(self):
        result = locks_of("SELECT * FROM t")
        assert result.known is False
        assert result.relations == ()
        assert result.strongest is None

    def test_statement_without_relation_lock(self):
        result = locks_of("CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'select 1'")
        assert result.known is True
        assert result.relations == ()

    def test_strongest(self):
        result = locks_of("ALTER TABLE a ADD CONSTRAINT f FOREIGN KEY (x) REFERENCES b, ADD COLUMN y int")
        assert result.strongest is AE

    def test_schema_qualified_name(self):
        assert facts("ALTER TABLE public.users ADD COLUMN age int") == [("public", "users", AE, False, False)]


class TestAddColumn:
    def test_plain_column(self):
        assert facts("ALTER TABLE t ADD COLUMN c int") == [(None, "t", AE, False, False)]

    def test_constant_default(self):
        assert facts("ALTER TABLE t ADD COLUMN c int NOT NULL DEFAULT 0") == [(None, "t", AE, False, False)]

    def test_stable_default(self):
        assert facts("ALTER TABLE t ADD COLUMN c timestamptz DEFAULT now()") == [(None, "t", AE, False, False)]

    def test_volatile_default_rewrites(self):
        relation = only("ALTER TABLE t ADD COLUMN c uuid DEFAULT gen_random_uuid()")
        assert (relation.rewrite, relation.scan) == (True, True)
        assert "volatile" in relation.notes[0]

    def test_unknown_function_default(self):
        relation = only("ALTER TABLE t ADD COLUMN c int DEFAULT my_fn()")
        assert relation.rewrite is None
        assert "my_fn()" in relation.notes[0]

    @pytest.mark.parametrize("type_name", ["serial", "bigserial", "smallserial"])
    def test_serial_rewrites(self, type_name: str):
        relation = only(f"ALTER TABLE t ADD COLUMN c {type_name}")
        assert relation.rewrite is True
        assert "nextval" in relation.notes[0]

    def test_identity_rewrites(self):
        assert only("ALTER TABLE t ADD COLUMN c int GENERATED ALWAYS AS IDENTITY").rewrite is True

    def test_stored_generated_rewrites(self):
        assert only("ALTER TABLE t ADD COLUMN c int GENERATED ALWAYS AS (a + 1) STORED").rewrite is True

    def test_virtual_generated_does_not_rewrite(self):
        assert only("ALTER TABLE t ADD COLUMN c int GENERATED ALWAYS AS (a + 1)").rewrite is False

    def test_not_null_without_default_scans(self):
        assert facts("ALTER TABLE t ADD COLUMN c int NOT NULL") == [(None, "t", AE, False, True)]

    def test_user_type_is_unknown(self):
        relation = only("ALTER TABLE t ADD COLUMN c mood")
        assert (relation.rewrite, relation.scan) == (None, None)
        assert "domain" in relation.notes[0]

    def test_check_constraint_scans(self):
        assert only("ALTER TABLE t ADD COLUMN c int CHECK (c > 0)").scan is True

    def test_unique_builds_index(self):
        assert only("ALTER TABLE t ADD COLUMN c int UNIQUE").scan is True

    def test_references_locks_other_table(self):
        assert facts("ALTER TABLE t ADD COLUMN c int REFERENCES s.p") == [
            (None, "t", AE, False, True),
            ("s", "p", SRE, False, False),
        ]


class TestAddConstraint:
    def test_foreign_key(self):
        assert facts("ALTER TABLE a ADD CONSTRAINT f FOREIGN KEY (x) REFERENCES s.b") == [
            (None, "a", SRE, False, True),
            ("s", "b", SRE, False, False),
        ]

    def test_foreign_key_not_valid(self):
        assert facts("ALTER TABLE a ADD CONSTRAINT f FOREIGN KEY (x) REFERENCES b NOT VALID") == [
            (None, "a", SRE, False, False),
            (None, "b", SRE, False, False),
        ]

    def test_check(self):
        assert facts("ALTER TABLE a ADD CONSTRAINT c CHECK (x > 0)") == [(None, "a", AE, False, True)]

    def test_check_not_valid(self):
        assert facts("ALTER TABLE a ADD CONSTRAINT c CHECK (x > 0) NOT VALID") == [(None, "a", AE, False, False)]

    def test_primary_key(self):
        assert facts("ALTER TABLE a ADD PRIMARY KEY (id)") == [(None, "a", AE, False, True)]

    def test_unique_using_index(self):
        assert facts("ALTER TABLE a ADD CONSTRAINT u UNIQUE USING INDEX i") == [(None, "a", AE, False, False)]

    def test_primary_key_using_index_is_unknown(self):
        relation = only("ALTER TABLE a ADD CONSTRAINT p PRIMARY KEY USING INDEX i")
        assert relation.scan is None
        assert relation.notes


class TestAlterTable:
    def test_validate_constraint(self):
        assert facts("ALTER TABLE a VALIDATE CONSTRAINT f") == [(None, "a", SUE, False, True)]

    def test_set_not_null(self):
        relation = only("ALTER TABLE a ALTER COLUMN b SET NOT NULL")
        assert (relation.mode, relation.scan) == (AE, None)
        assert "IS NOT NULL" in relation.notes[0]

    def test_alter_column_type(self):
        relation = only("ALTER TABLE a ALTER COLUMN b TYPE text")
        assert (relation.mode, relation.rewrite) == (AE, None)
        assert relation.notes

    def test_set_statistics(self):
        assert only("ALTER TABLE a ALTER COLUMN b SET STATISTICS 100").mode is SUE

    def test_storage_parameter(self):
        assert only("ALTER TABLE a SET (fillfactor = 70)").mode is SUE

    def test_autovacuum_parameter(self):
        assert only("ALTER TABLE a SET (autovacuum_enabled = false)").mode is SUE

    def test_other_parameter(self):
        assert only("ALTER TABLE a SET (security_barrier = true)").mode is AE

    def test_disable_trigger(self):
        assert only("ALTER TABLE a DISABLE TRIGGER t").mode is SRE

    @pytest.mark.parametrize(
        "sql",
        [
            "ALTER TABLE a SET LOGGED",
            "ALTER TABLE a SET UNLOGGED",
            "ALTER TABLE a SET TABLESPACE fast",
            "ALTER TABLE a SET ACCESS METHOD heap",
        ],
    )
    def test_rewrites(self, sql: str):
        assert (only(sql).mode, only(sql).rewrite) == (AE, True)

    def test_drop_column(self):
        assert facts("ALTER TABLE a DROP COLUMN b") == [(None, "a", AE, False, False)]

    def test_subcommands_merge(self):
        assert facts("ALTER TABLE a SET (fillfactor = 70), DROP COLUMN b") == [(None, "a", AE, False, False)]

    def test_attach_partition(self):
        parent, child = locks_of("ALTER TABLE p ATTACH PARTITION c FOR VALUES IN (1)").relations
        assert (parent.name, parent.mode) == ("p", SUE)
        assert (child.name, child.mode, child.scan) == ("c", AE, None)

    def test_detach_partition(self):
        assert facts("ALTER TABLE p DETACH PARTITION c") == [
            (None, "p", AE, False, False),
            (None, "c", AE, False, False),
        ]

    def test_detach_partition_concurrently(self):
        modes = {r.name: r.mode for r in locks_of("ALTER TABLE p DETACH PARTITION c CONCURRENTLY").relations}
        assert modes == {"p": SUE, "c": SUE}

    def test_inherit(self):
        assert facts("ALTER TABLE c INHERIT p") == [(None, "c", AE, False, False), (None, "p", SUE, False, False)]


class TestIndexes:
    def test_create_index(self):
        assert facts("CREATE INDEX i ON t (x)") == [(None, "t", LockMode.SHARE, False, True)]

    def test_create_index_concurrently(self):
        relation = only("CREATE INDEX CONCURRENTLY i ON t (x)")
        assert (relation.mode, relation.scan) == (SUE, True)
        assert relation.notes

    def test_create_index_on_only(self):
        assert only("CREATE INDEX i ON ONLY t (x)").scan is False

    def test_drop_index(self):
        relation = only("DROP INDEX s.i")
        assert (relation.schema, relation.name, relation.mode) == ("s", "i", AE)
        assert relation.notes == ("PostgreSQL also takes an ACCESS EXCLUSIVE lock on the table of index s.i.",)

    def test_drop_index_concurrently(self):
        relation = only("DROP INDEX CONCURRENTLY i")
        assert relation.mode is SUE
        assert "SHARE UPDATE EXCLUSIVE" in relation.notes[0]

    def test_rename_index(self):
        assert only("ALTER INDEX i RENAME TO j").mode is SUE

    def test_reindex_table(self):
        relation = only("REINDEX TABLE t")
        assert (relation.mode, relation.scan) == (LockMode.SHARE, True)
        assert relation.notes

    def test_reindex_index(self):
        assert only("REINDEX INDEX i").mode is AE

    def test_reindex_concurrently(self):
        assert only("REINDEX TABLE CONCURRENTLY t").mode is SUE

    def test_reindex_schema(self):
        result = locks_of("REINDEX SCHEMA s")
        assert result.relations == ()
        assert result.notes


class TestOtherStatements:
    def test_drop_tables_cascade(self):
        result = locks_of("DROP TABLE a, b CASCADE")
        assert [(r.name, r.mode) for r in result.relations] == [("a", AE), ("b", AE)]
        assert "CASCADE" in result.notes[0]

    def test_drop_trigger_locks_table(self):
        assert facts("DROP TRIGGER t ON s.tbl") == [("s", "tbl", AE, False, False)]

    def test_drop_policy_locks_table(self):
        assert facts("DROP POLICY p ON tbl") == [(None, "tbl", AE, False, False)]

    def test_create_trigger(self):
        sql = "CREATE TRIGGER t BEFORE INSERT ON tbl FOR EACH ROW EXECUTE FUNCTION f()"
        assert facts(sql) == [(None, "tbl", SRE, False, False)]

    def test_create_policy(self):
        assert facts("CREATE POLICY p ON tbl USING (true)") == [(None, "tbl", AE, False, False)]

    def test_create_table_with_foreign_keys(self):
        sql = "CREATE TABLE c (x int REFERENCES p, y int, FOREIGN KEY (y) REFERENCES q)"
        assert facts(sql) == [(None, "p", SRE, False, False), (None, "q", SRE, False, False)]

    def test_create_partition(self):
        relation = only("CREATE TABLE c PARTITION OF p FOR VALUES IN (1)")
        assert (relation.name, relation.mode) == ("p", AE)
        assert relation.notes

    def test_create_or_replace_view(self):
        relation = only("CREATE OR REPLACE VIEW v AS SELECT 1")
        assert relation.mode is AE
        assert relation.notes

    def test_comment(self):
        assert facts("COMMENT ON COLUMN s.t.c IS 'x'") == [("s", "t", SUE, False, False)]

    def test_truncate(self):
        assert facts("TRUNCATE a, b") == [(None, "a", AE, False, False), (None, "b", AE, False, False)]

    def test_vacuum_full(self):
        assert facts("VACUUM FULL a") == [(None, "a", AE, True, True)]

    def test_vacuum(self):
        assert facts("VACUUM a") == [(None, "a", SUE, False, True)]

    def test_analyze(self):
        assert facts("ANALYZE a") == [(None, "a", SUE, False, False)]

    def test_cluster(self):
        assert facts("CLUSTER a USING i") == [(None, "a", AE, True, True)]

    def test_refresh_materialized_view(self):
        assert facts("REFRESH MATERIALIZED VIEW m") == [(None, "m", AE, True, True)]

    def test_refresh_materialized_view_concurrently(self):
        assert facts("REFRESH MATERIALIZED VIEW CONCURRENTLY m") == [(None, "m", LockMode.EXCLUSIVE, False, True)]

    def test_lock_statement(self):
        assert facts("LOCK a IN ROW EXCLUSIVE MODE") == [(None, "a", LockMode.ROW_EXCLUSIVE, False, False)]

    def test_lock_default_mode(self):
        assert only("LOCK a").mode is AE

    def test_alter_sequence(self):
        assert only("ALTER SEQUENCE s RESTART").mode is SRE

    def test_rename_column(self):
        assert facts("ALTER TABLE a RENAME COLUMN b TO c") == [(None, "a", AE, False, False)]

    def test_create_statistics(self):
        assert facts("CREATE STATISTICS st ON a, b FROM t") == [(None, "t", SUE, False, False)]
