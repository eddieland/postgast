"""Tests for Transformer, the visitor that changes a parse tree in place."""

from __future__ import annotations

import pytest

import postgast.pg_query_pb2 as pb
from postgast import Ancestor, Transformer, deparse, parse, wrap
from postgast.walk import unwrap_node


class RenameTables(Transformer):
    def __init__(self, renames: dict[str, str]) -> None:
        """Store the map from old table name to new table name."""
        super().__init__()
        self.renames = renames

    def visit_RangeVar(self, node: pb.RangeVar) -> None:
        node.relname = self.renames.get(node.relname, node.relname)


class TestRename:
    def test_rename_every_table(self) -> None:
        sql = "SELECT * FROM a JOIN b ON a.id = b.id WHERE x IN (SELECT y FROM a) AND EXISTS (SELECT 1 FROM c)"
        tree = RenameTables({"a": "a2", "b": "b2", "c": "c2"}).transform(parse(sql))
        assert deparse(tree) == (
            "SELECT * FROM a2 JOIN b2 ON a.id = b.id WHERE x IN (SELECT y FROM a2) AND EXISTS (SELECT 1 FROM c2)"
        )

    def test_rename_in_dml_and_ddl(self) -> None:
        sql = "INSERT INTO a SELECT * FROM b; UPDATE a SET x = 1; CREATE INDEX ON a (x)"
        tree = RenameTables({"a": "z"}).transform(parse(sql))
        assert deparse(tree) == "INSERT INTO z SELECT * FROM b; UPDATE z SET x = 1; CREATE INDEX ON z USING btree (x)"

    def test_replace_with_new_message(self) -> None:
        class Qualify(Transformer):
            def visit_RangeVar(self, node: pb.RangeVar) -> pb.RangeVar:
                return pb.RangeVar(schemaname="app", relname=node.relname, inh=node.inh, relpersistence="p")

        tree = Qualify().transform(parse("SELECT * FROM t, u"))
        assert deparse(tree) == "SELECT * FROM app.t, app.u"

    def test_transform_returns_same_tree(self) -> None:
        tree = parse("SELECT 1 FROM t")
        assert RenameTables({}).transform(tree) is tree


class TestRemove:
    def test_remove_one_target(self) -> None:
        class DropColumn(Transformer):
            def visit_ResTarget(self, node: pb.ResTarget) -> object:
                if node.val.column_ref.fields[-1].string.sval == "password":
                    return self.REMOVE
                return None

        tree = DropColumn().transform(parse("SELECT id, password, name FROM users"))
        assert deparse(tree) == "SELECT id, name FROM users"

    def test_remove_adjacent_items(self) -> None:
        class DropConstants(Transformer):
            def visit_ResTarget(self, node: pb.ResTarget) -> object:
                return self.REMOVE if node.val.HasField("a_const") else None

        tree = DropConstants().transform(parse("SELECT 1, 2, a, 3, 4, b, 5"))
        assert deparse(tree) == "SELECT a, b"

    def test_remove_single_field_clears_it(self) -> None:
        class DropWhere(Transformer):
            def visit_SelectStmt(self, node: pb.SelectStmt) -> None:
                self.generic_visit(node)

            def visit_A_Expr(self, node: pb.A_Expr) -> object:
                del node
                if self.ancestors[-1].field == "where_clause":
                    return self.REMOVE
                return None

        tree = DropWhere().transform(parse("SELECT a + 1 FROM t WHERE a > 1"))
        assert deparse(tree) == "SELECT a + 1 FROM t"

    def test_remove_root_raises(self) -> None:
        class RemoveAll(Transformer):
            def visit_ParseResult(self, node: pb.ParseResult) -> object:
                del node
                return self.REMOVE

        with pytest.raises(ValueError, match="root"):
            RemoveAll().transform(parse("SELECT 1"))

    def test_remove_statement(self) -> None:
        class DropDeletes(Transformer):
            def visit_RawStmt(self, node: pb.RawStmt) -> object:
                return self.REMOVE if node.stmt.HasField("delete_stmt") else self.SKIP

        tree = DropDeletes().transform(parse("SELECT 1; DELETE FROM t; SELECT 2"))
        assert deparse(tree) == "SELECT 1; SELECT 2"


class TestReplace:
    def test_replace_node_with_its_child(self) -> None:
        class StripAddition(Transformer):
            def visit_A_Expr(self, node: pb.A_Expr) -> pb.Node:
                return node.lexpr

        tree = StripAddition().transform(parse("SELECT a + 1 FROM t"))
        assert deparse(tree) == "SELECT a FROM t"

    def test_replace_node_with_other_type(self) -> None:
        class ConstToParam(Transformer):
            def __init__(self) -> None:
                super().__init__()
                self.count = 0

            def visit_A_Const(self, node: pb.A_Const) -> pb.ParamRef:
                del node
                self.count += 1
                return pb.ParamRef(number=self.count)

        tree = ConstToParam().transform(parse("SELECT * FROM t WHERE a = 1 AND b = 'x'"))
        assert deparse(tree) == "SELECT * FROM t WHERE a = $1 AND b = $2"

    def test_replacement_is_not_visited(self) -> None:
        visited: list[str] = []

        class Wrap(Transformer):
            def visit_ColumnRef(self, node: pb.ColumnRef) -> pb.FuncCall:
                visited.append(node.fields[-1].string.sval)
                return pb.FuncCall(funcname=[pb.Node(string=pb.String(sval="lower"))], args=[pb.Node(column_ref=node)])

        tree = Wrap().transform(parse("SELECT a FROM t"))
        assert deparse(tree) == "SELECT lower(a) FROM t"
        assert visited == ["a"]

    def test_replace_with_typed_wrapper(self) -> None:
        other = parse("SELECT * FROM other").stmts[0].stmt.select_stmt.from_clause[0].range_var

        class Swap(Transformer):
            def visit_RangeVar(self, node: pb.RangeVar) -> object:
                del node
                return wrap(other)

        tree = Swap().transform(parse("SELECT * FROM t"))
        assert deparse(tree) == "SELECT * FROM other"

    def test_wrong_type_in_concrete_field_raises(self) -> None:
        class Bad(Transformer):
            def visit_RangeVar(self, node: pb.RangeVar) -> pb.ColumnRef:
                del node
                return pb.ColumnRef()

        # UPDATE stores its target in a RangeVar field, not in a Node field.
        with pytest.raises(TypeError, match="RangeVar"):
            Bad().transform(parse("UPDATE t SET a = 1"))

    def test_replace_root(self) -> None:
        replacement = parse("SELECT 2")

        class NewRoot(Transformer):
            def visit_ParseResult(self, node: pb.ParseResult) -> pb.ParseResult:
                del node
                return replacement

        assert NewRoot().transform(parse("SELECT 1")) is replacement


class TestAncestors:
    def test_find_ancestor_tells_clause(self) -> None:
        found: list[tuple[str, str, bool]] = []

        class Where(Transformer):
            def visit_ColumnRef(self, node: pb.ColumnRef) -> None:
                select = self.find_ancestor(pb.SelectStmt)
                assert select is not None
                clause = next(a.field for a in reversed(self.ancestors) if a.node is select)
                found.append((node.fields[-1].string.sval, clause, self.find_ancestor(pb.SubLink) is not None))

        Where().transform(parse("SELECT a FROM t WHERE b IN (SELECT c FROM u) ORDER BY d"))
        assert found == [
            ("a", "target_list", False),
            ("b", "where_clause", True),
            ("c", "target_list", True),
            ("d", "sort_clause", False),
        ]

    def test_ancestors_hold_fields_and_indexes(self) -> None:
        paths: list[tuple[Ancestor, ...]] = []

        class Record(Transformer):
            def visit_ResTarget(self, node: pb.ResTarget) -> object:
                del node
                paths.append(tuple(self.ancestors))
                return self.SKIP

        tree = parse("SELECT a, b")
        Record().transform(tree)
        select = unwrap_node(tree.stmts[0].stmt)
        assert [[(type(a.node).__name__, a.field, a.position) for a in path] for path in paths] == [
            [("ParseResult", "stmts", 0), ("RawStmt", "stmt", None), ("SelectStmt", "target_list", 0)],
            [("ParseResult", "stmts", 0), ("RawStmt", "stmt", None), ("SelectStmt", "target_list", 1)],
        ]
        assert paths[0][-1].node is select

    def test_ancestor_indexes_after_removal(self) -> None:
        indexes: list[int | None] = []

        class Record(Transformer):
            def visit_ResTarget(self, node: pb.ResTarget) -> object:
                indexes.append(self.ancestors[-1].position)
                return self.REMOVE if node.name == "x" else self.SKIP

        Record().transform(parse("SELECT 1 AS x, 2 AS y, 3 AS x, 4 AS z"))
        assert indexes == [0, 0, 1, 1]

    def test_root_has_no_ancestors(self) -> None:
        seen: list[int] = []

        class Root(Transformer):
            def visit_ParseResult(self, node: pb.ParseResult) -> object:
                del node
                seen.append(len(self.ancestors))
                assert self.find_ancestor(pb.SelectStmt) is None
                return self.SKIP

        Root().transform(parse("SELECT 1"))
        assert seen == [0]


class TestSkip:
    def test_skip_children(self) -> None:
        class OuterOnly(RenameTables):
            def visit_SubLink(self, node: pb.SubLink) -> object:
                del node
                return self.SKIP

        tree = OuterOnly({"t": "t2"}).transform(parse("SELECT * FROM t WHERE x IN (SELECT y FROM t)"))
        assert deparse(tree) == "SELECT * FROM t2 WHERE x IN (SELECT y FROM t)"

    def test_post_order_with_generic_visit(self) -> None:
        order: list[str] = []

        class PostOrder(Transformer):
            def visit_SelectStmt(self, node: pb.SelectStmt) -> object:
                self.generic_visit(node)
                order.append("SelectStmt")
                return self.SKIP

            def visit_RangeVar(self, node: pb.RangeVar) -> None:
                order.append(node.relname)

        PostOrder().transform(parse("SELECT * FROM t WHERE x IN (SELECT 1 FROM u)"))
        assert order == ["t", "u", "SelectStmt", "SelectStmt"]


def test_subclass_without_super_init() -> None:
    class NoInit(Transformer):
        def __init__(self) -> None:  # pyright: ignore[reportMissingSuperCall]
            self.names: list[str] = []

        def visit_RangeVar(self, node: pb.RangeVar) -> None:
            self.names.append(node.relname)
            assert len(self.ancestors) > 0

    transformer = NoInit()
    transformer.transform(parse("SELECT * FROM t"))
    assert transformer.names == ["t"]


def test_accepts_typed_root() -> None:
    tree = parse("SELECT * FROM t")
    result = RenameTables({"t": "u"}).transform(wrap(tree))
    assert result is tree
    assert deparse(tree) == "SELECT * FROM u"


def test_root_replacement_with_other_type_raises() -> None:
    class ToUpdate(Transformer):
        def visit_ParseResult(self, node: pb.ParseResult) -> pb.RawStmt:
            del node
            return pb.RawStmt()

    with pytest.raises(TypeError, match="ParseResult"):
        ToUpdate().transform(parse("SELECT 1"))
