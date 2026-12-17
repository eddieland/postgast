"""Tests for typed AST wrapper classes."""

from __future__ import annotations

import pytest

import postgast
import postgast.pg_query_pb2 as pb
from postgast.nodes import (
    A_Const,
    A_Expr,
    Alias,
    AstNode,
    ColumnRef,
    CreateStmt,
    DeleteStmt,
    FuncCall,
    InsertStmt,
    Integer,
    ParseResult,
    RangeVar,
    RawStmt,
    ResTarget,
    SelectStmt,
    String,
    UpdateStmt,
    wrap,
)


def _parse_wrap(sql: str) -> AstNode:
    """Parse SQL and wrap the result."""
    return wrap(postgast.parse(sql))


def _first_stmt(sql: str) -> AstNode:
    """Parse SQL, wrap, and return the inner statement."""
    tree = _parse_wrap(sql)
    return tree.stmts[0].stmt


class TestWrapDispatch:
    """wrap() produces the correct wrapper type for major node types."""

    def test_select_stmt(self) -> None:
        stmt = _first_stmt("SELECT 1")
        assert isinstance(stmt, SelectStmt)

    def test_insert_stmt(self) -> None:
        stmt = _first_stmt("INSERT INTO t VALUES (1)")
        assert isinstance(stmt, InsertStmt)

    def test_delete_stmt(self) -> None:
        stmt = _first_stmt("DELETE FROM t")
        assert isinstance(stmt, DeleteStmt)

    def test_update_stmt(self) -> None:
        stmt = _first_stmt("UPDATE t SET x = 1")
        assert isinstance(stmt, UpdateStmt)

    def test_create_stmt(self) -> None:
        stmt = _first_stmt("CREATE TABLE t (id int)")
        assert isinstance(stmt, CreateStmt)

    def test_range_var(self) -> None:
        stmt = _first_stmt("SELECT * FROM users")
        assert isinstance(stmt, SelectStmt)
        tbl = stmt.from_clause[0]
        assert isinstance(tbl, RangeVar)

    def test_column_ref(self) -> None:
        stmt = _first_stmt("SELECT name FROM users")
        target = stmt.target_list[0]
        assert isinstance(target, ResTarget)
        assert isinstance(target.val, ColumnRef)

    def test_a_expr(self) -> None:
        stmt = _first_stmt("SELECT * FROM t WHERE x = 1")
        assert isinstance(stmt.where_clause, A_Expr)

    def test_func_call(self) -> None:
        stmt = _first_stmt("SELECT count(*) FROM t")
        target = stmt.target_list[0]
        assert isinstance(target.val, FuncCall)

    def test_a_const(self) -> None:
        stmt = _first_stmt("SELECT 42")
        target = stmt.target_list[0]
        assert isinstance(target.val, A_Const)


class TestNodeOneofUnwrapping:
    """Node oneof wrappers are transparently unwrapped."""

    def test_stmt_unwrapped(self) -> None:
        tree = _parse_wrap("SELECT 1")
        raw_stmt = tree.stmts[0]
        assert isinstance(raw_stmt, RawStmt)
        # stmt field is a Node oneof in protobuf, should be unwrapped
        inner = raw_stmt.stmt
        assert isinstance(inner, SelectStmt)
        assert type(inner).__name__ != "Node"

    def test_where_clause_unwrapped(self) -> None:
        stmt = _first_stmt("SELECT * FROM t WHERE x = 1")
        where = stmt.where_clause
        assert isinstance(where, A_Expr)


class TestScalarFieldAccess:
    """Scalar fields return the correct Python types."""

    def test_relname_string(self) -> None:
        stmt = _first_stmt("SELECT * FROM users")
        tbl = stmt.from_clause[0]
        assert isinstance(tbl, RangeVar)
        assert tbl.relname == "users"
        assert isinstance(tbl.relname, str)

    def test_stmt_location_int(self) -> None:
        tree = _parse_wrap("SELECT 1")
        raw_stmt = tree.stmts[0]
        assert isinstance(raw_stmt, RawStmt)
        assert isinstance(raw_stmt.stmt_location, int)
        assert raw_stmt.stmt_location == 0


class TestConcreteMessageFieldAccess:
    """Concrete message fields return the correct wrapper type."""

    def test_insert_relation(self) -> None:
        stmt = _first_stmt("INSERT INTO t VALUES (1)")
        assert isinstance(stmt, InsertStmt)
        assert isinstance(stmt.relation, RangeVar)
        assert stmt.relation.relname == "t"


class TestPolymorphicFieldAccess:
    """Polymorphic (Node) fields return an AstNode subclass."""

    def test_where_clause_is_ast_node(self) -> None:
        stmt = _first_stmt("SELECT * FROM t WHERE x = 1")
        where = stmt.where_clause
        assert isinstance(where, AstNode)
        assert isinstance(where, A_Expr)

    def test_unset_where_clause_is_none(self) -> None:
        stmt = _first_stmt("SELECT 1")
        assert isinstance(stmt, SelectStmt)
        assert stmt.where_clause is None


class TestRepeatedFieldAccess:
    """Repeated fields return lists."""

    def test_target_list_is_list(self) -> None:
        stmt = _first_stmt("SELECT a, b, c FROM t")
        targets = stmt.target_list
        assert isinstance(targets, list)
        assert len(targets) == 3
        assert all(isinstance(t, AstNode) for t in targets)

    def test_empty_repeated_field(self) -> None:
        stmt = _first_stmt("SELECT 1")
        assert isinstance(stmt, SelectStmt)
        assert stmt.from_clause == []


class TestPatternMatching:
    """Structural pattern matching works with wrappers."""

    def test_match_select_stmt(self) -> None:
        stmt = _first_stmt("SELECT 1")
        matched = False
        match stmt:
            case SelectStmt():
                matched = True
        assert matched

    def test_match_with_field_extraction(self) -> None:
        stmt = _first_stmt("SELECT * FROM users WHERE active")
        match stmt:
            case SelectStmt(from_clause=tables, where_clause=where):
                assert len(tables) == 1
                assert isinstance(tables[0], RangeVar)
                assert where is not None
            case _:
                raise AssertionError("Should have matched SelectStmt")

    def test_match_insert(self) -> None:
        stmt = _first_stmt("INSERT INTO t VALUES (1)")
        match stmt:
            case InsertStmt(relation=RangeVar() as rv):
                assert rv.relname == "t"
            case _:
                raise AssertionError("Should have matched InsertStmt")

    def test_match_multiple_cases(self) -> None:
        results = []
        for sql in ["SELECT 1", "INSERT INTO t VALUES (1)", "DELETE FROM t"]:
            stmt = _first_stmt(sql)
            match stmt:
                case SelectStmt():
                    results.append("select")
                case InsertStmt():
                    results.append("insert")
                case DeleteStmt():
                    results.append("delete")
        assert results == ["select", "insert", "delete"]


class TestReprAndEquality:
    """__repr__, __eq__, and __hash__ work correctly."""

    def test_repr(self) -> None:
        stmt = _first_stmt("SELECT 1")
        assert repr(stmt) == "SelectStmt(...)"

    def test_eq_same_pb(self) -> None:
        tree = postgast.parse("SELECT 1")
        a = wrap(tree)
        b = wrap(tree)
        assert a == b

    def test_eq_different_pb(self) -> None:
        a = _parse_wrap("SELECT 1")
        b = _parse_wrap("SELECT 2")
        assert a != b

    def test_hash_identity_based(self) -> None:
        tree = postgast.parse("SELECT 1")
        a = wrap(tree)
        b = wrap(tree)
        # hash is identity-based, so same pb gives same hash
        assert hash(a) == hash(b)


class TestRoundtrip:
    """Wrapper preserves the original protobuf message."""

    def test_pb_attribute(self) -> None:
        tree = postgast.parse("SELECT 1")
        wrapped = wrap(tree)
        assert wrapped._pb is tree

    def test_wrap_idempotent(self) -> None:
        wrapped = _parse_wrap("SELECT 1")
        double_wrapped = wrap(wrapped)
        assert double_wrapped is wrapped


class TestConstruct:
    """Wrappers can be built from keyword arguments."""

    def test_build_select(self) -> None:
        tree = ParseResult(
            stmts=[
                RawStmt(
                    stmt=SelectStmt(
                        target_list=[ResTarget(val=ColumnRef(fields=[String(sval="id")]))],
                        from_clause=[RangeVar(relname="t", inh=True)],
                    )
                )
            ]
        )
        assert postgast.deparse(tree) == "SELECT id FROM t"

    def test_new_message_has_defaults(self) -> None:
        node = RangeVar()
        assert isinstance(node._pb, pb.RangeVar)
        assert node.relname == ""
        assert node.alias is None

    def test_wrap_existing_message_shares_it(self) -> None:
        message = pb.RangeVar(relname="t")
        node = RangeVar(message)
        node.relname = "u"
        assert message.relname == "u"

    def test_message_and_keywords(self) -> None:
        with pytest.raises(TypeError, match="not both"):
            RangeVar(pb.RangeVar(), relname="t")

    def test_unknown_keyword(self) -> None:
        with pytest.raises(TypeError, match="unexpected keyword argument 'nope'"):
            RangeVar(nope=1)

    def test_keyword_field_name(self) -> None:
        from postgast.nodes import CreateConversionStmt

        stmt = CreateConversionStmt(def_=True)
        assert stmt.def_
        assert stmt._pb.ListFields()[0][0].name == "def"
        assert stmt.to_dict() == {"_type": "CreateConversionStmt", "def_": True}

    def test_base_class_needs_message(self) -> None:
        with pytest.raises(TypeError, match="no protobuf message type"):
            AstNode()

    def test_nested_message_type(self) -> None:
        from postgast.nodes import SummaryResult_Table

        table = SummaryResult_Table(name="t")
        assert table.name == "t"

    def test_oneof_value(self) -> None:
        const = A_Const(val=Integer(ival=2))
        assert isinstance(const.val, Integer)
        assert const.val.ival == 2
        const.val = String(sval="x")
        assert isinstance(const.val, String)
        const.val = None
        assert const.val is None

    def test_oneof_wrong_type(self) -> None:
        with pytest.raises(TypeError, match="A_Const.val takes one of Integer"):
            A_Const(val=RangeVar())


class TestEdit:
    """Setters write to the protobuf message below the wrapper."""

    def test_rename_table(self) -> None:
        tree = postgast.parse("SELECT * FROM users WHERE x = 1")
        stmt = wrap(tree).stmts[0].stmt
        stmt.from_clause[0].relname = "accounts"
        assert postgast.deparse(tree) == "SELECT * FROM accounts WHERE x = 1"

    def test_clear_node_field(self) -> None:
        tree = postgast.parse("SELECT * FROM t WHERE x = 1")
        stmt = wrap(tree).stmts[0].stmt
        stmt.where_clause = None
        assert stmt.where_clause is None
        assert postgast.deparse(tree) == "SELECT * FROM t"

    def test_replace_list(self) -> None:
        tree = postgast.parse("SELECT a FROM t")
        stmt = wrap(tree).stmts[0].stmt
        stmt.target_list = [*stmt.target_list, ResTarget(val=A_Const(val=Integer(ival=2)))]
        assert postgast.deparse(tree) == "SELECT a, 2 FROM t"

    def test_reorder_list(self) -> None:
        tree = postgast.parse("SELECT a, b FROM t")
        stmt = wrap(tree).stmts[0].stmt
        stmt.target_list = list(reversed(stmt.target_list))
        assert postgast.deparse(tree) == "SELECT b, a FROM t"

    def test_scalar_list(self) -> None:
        from postgast.nodes import RTEPermissionInfo

        info = RTEPermissionInfo(selected_cols=[1, 2])
        info.selected_cols = [*info.selected_cols, 3]
        assert info.selected_cols == [1, 2, 3]

    def test_set_concrete_message_field(self) -> None:
        tree = postgast.parse("SELECT * FROM t")
        table = wrap(tree).stmts[0].stmt.from_clause[0]
        table.alias = Alias(aliasname="z")
        assert postgast.deparse(tree) == "SELECT * FROM t z"

    def test_assignment_copies(self) -> None:
        tree = postgast.parse("SELECT * FROM t")
        table = wrap(tree).stmts[0].stmt.from_clause[0]
        alias = Alias(aliasname="z")
        table.alias = alias
        alias.aliasname = "q"
        assert table.alias.aliasname == "z"

    def test_assign_own_child(self) -> None:
        tree = postgast.parse("SELECT * FROM t z")
        table = wrap(tree).stmts[0].stmt.from_clause[0]
        table.alias = table.alias
        assert postgast.deparse(tree) == "SELECT * FROM t z"

    def test_raw_message_accepted(self) -> None:
        tree = postgast.parse("SELECT * FROM t")
        stmt = wrap(tree).stmts[0].stmt
        stmt.where_clause = pb.Node(column_ref=pb.ColumnRef(fields=[pb.Node(string=pb.String(sval="ok"))]))
        assert postgast.deparse(tree) == "SELECT * FROM t WHERE ok"

    def test_wrong_concrete_type(self) -> None:
        table = RangeVar()
        with pytest.raises(TypeError, match="RangeVar.alias takes Alias, not RangeVar"):
            table.alias = RangeVar()

    def test_not_a_node(self) -> None:
        stmt = SelectStmt()
        with pytest.raises(TypeError, match="where_clause takes a node, not str"):
            stmt.where_clause = "x"

    def test_list_field_rejects_single_node(self) -> None:
        stmt = SelectStmt()
        with pytest.raises(TypeError, match="takes a list, not ResTarget"):
            stmt.target_list = ResTarget()

    def test_failed_list_assignment_keeps_old_list(self) -> None:
        tree = postgast.parse("SELECT a FROM t")
        stmt = wrap(tree).stmts[0].stmt
        with pytest.raises(TypeError):
            stmt.target_list = [ResTarget(), "x"]
        assert postgast.deparse(tree) == "SELECT a FROM t"

    def test_scalar_type_checked_by_protobuf(self) -> None:
        with pytest.raises(TypeError):
            RangeVar(relname=1)


class TestToDict:
    """to_dict() converts a wrapper tree to plain values."""

    def test_select(self) -> None:
        stmt = _first_stmt("SELECT id FROM t")
        assert stmt.to_dict() == {
            "_type": "SelectStmt",
            "target_list": [
                {
                    "_type": "ResTarget",
                    "val": {
                        "_type": "ColumnRef",
                        "fields": [{"_type": "String", "sval": "id"}],
                        "location": 7,
                    },
                    "location": 7,
                }
            ],
            "from_clause": [
                {"_type": "RangeVar", "relname": "t", "inh": True, "relpersistence": "p", "location": 15},
            ],
            "limit_option": "LIMIT_OPTION_DEFAULT",
            "op": "SETOP_NONE",
        }
