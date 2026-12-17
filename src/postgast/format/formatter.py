"""SQL formatter class and entry point."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import postgast.pg_query_pb2 as pb
from postgast.deparse import deparse
from postgast.errors import FormatCheckError
from postgast.format.check import same_tree
from postgast.format.constants import (
    FRAMEOPTION_BETWEEN,
    FRAMEOPTION_END_CURRENT_ROW,
    FRAMEOPTION_END_OFFSET_FOLLOWING,
    FRAMEOPTION_END_OFFSET_PRECEDING,
    FRAMEOPTION_END_UNBOUNDED_FOLLOWING,
    FRAMEOPTION_END_UNBOUNDED_PRECEDING,
    FRAMEOPTION_EXCLUDE_CURRENT_ROW,
    FRAMEOPTION_EXCLUDE_GROUP,
    FRAMEOPTION_EXCLUDE_TIES,
    FRAMEOPTION_GROUPS,
    FRAMEOPTION_NONDEFAULT,
    FRAMEOPTION_ROWS,
    FRAMEOPTION_START_CURRENT_ROW,
    FRAMEOPTION_START_OFFSET_FOLLOWING,
    FRAMEOPTION_START_OFFSET_PRECEDING,
    FRAMEOPTION_START_UNBOUNDED_PRECEDING,
    GROUPING_SET_KW,
    TYPE_MAP,
)
from postgast.format.utils import pascal_to_snake, quote_ident
from postgast.parse import parse
from postgast.precedence import Side, needs_parens
from postgast.walk import Visitor, unwrap_node

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from google.protobuf.message import Message

    from postgast.pg_query_pb2 import ParseResult


def format_sql(sql: str | ParseResult, *, line_width: int = 88, check: bool = False) -> str:
    """Format a SQL string or ParseResult into a canonical, readable layout.

    Args:
        sql: A SQL string or an already-parsed ``ParseResult``.
        line_width: Target maximum line width (default 88).  Lists that fit within the
            budget are rendered inline; longer ones are expanded to one-item-per-line.
        check: When ``True``, parse the output and compare its tree with the input tree. The comparison ignores
            byte offsets. It also ignores the changes that the formatter makes by design: it removes the
            ``pg_catalog`` schema from function and type names, and it can write a function call in another form.
            Use this argument when you write the output to a file. The check parses the SQL a second time.

    Returns:
        A pretty-printed SQL string with uppercase keywords, clause-per-line layout, and indented bodies. Each statement
        ends with a semicolon.

    Raises:
        PgQueryError: If *sql* is a string that cannot be parsed, or if *check* is ``True`` and the output cannot be
            parsed.
        FormatCheckError: If *check* is ``True`` and the output parses to another tree.

    Examples:
        >>> from postgast import format_sql
        >>> print(format_sql("select a, b from t where a > 1", check=True))
        SELECT a, b
        FROM t
        WHERE a > 1;
    """
    tree: ParseResult = parse(sql) if isinstance(sql, str) else sql
    formatter = _SqlFormatter(line_width=line_width)
    parts: list[str] = []
    for raw_stmt in tree.stmts:
        stmt = unwrap_node(raw_stmt.stmt)
        formatter.reset()
        formatter.visit(stmt)
        parts.append(formatter.get_output())
    output = ";\n\n".join(parts) + ";" if parts else ""
    if check and not same_tree(tree, parse(output)):
        original = sql if isinstance(sql, str) else deparse(sql)
        raise FormatCheckError(original, output)
    return output


class _SqlFormatter(Visitor):
    """AST visitor that emits formatted SQL."""

    def __init__(self, *, line_width: int = 88) -> None:
        self._line_width = line_width
        self._parts: list[str] = []
        self._depth: int = 0
        self._at_line_start: bool = True
        self._in_clause_context: bool = False

    def reset(self) -> None:
        self._parts.clear()
        self._depth = 0
        self._at_line_start = True
        self._in_clause_context = False

    def get_output(self) -> str:
        return "".join(self._parts).rstrip()

    # ── Emit helpers ──────────────────────────────────────────────

    def _emit(self, text: str) -> None:
        if self._at_line_start and text and text != "\n":
            self._parts.append("  " * self._depth)
            self._at_line_start = False
        self._parts.append(text)

    def _newline(self) -> None:
        self._parts.append("\n")
        self._at_line_start = True

    def _indent(self) -> None:
        self._depth += 1

    def _dedent(self) -> None:
        self._depth -= 1

    @property
    def _current_line_length(self) -> int:
        """Length of the current (possibly incomplete) line being built."""
        if self._at_line_start:
            return 2 * self._depth
        length = 0
        for part in reversed(self._parts):
            nl = part.rfind("\n")
            if nl != -1:
                length += len(part) - nl - 1
                break
            length += len(part)
        return length

    def _fits_inline(
        self,
        items: Sequence[Any],
        *,
        visit: Callable[[Any], None] | None = None,
        prefix: str = " ",
    ) -> bool:
        """Check if rendering *items* as a comma-separated inline list fits in the line budget.

        The check accounts for the current line position, *prefix* (e.g. ``" "``), and
        the rendered width of each item.  Returns ``False`` when any single item contains
        a newline (e.g. a subquery) regardless of width.
        """
        fn = visit or self._visit_node
        rendered: list[str] = []
        for item in items:
            text = self._fmt_with(fn, item)
            if "\n" in text:
                return False
            rendered.append(text)
        inline = prefix + ", ".join(rendered)
        return self._current_line_length + len(inline) <= self._line_width

    def _fmt_with(self, fn: Callable[[Any], None], item: Any) -> str:
        """Render *item* via *fn* into a throwaway buffer and return the text."""
        saved_parts = self._parts
        saved_depth = self._depth
        saved_at_line_start = self._at_line_start
        self._parts = []
        self._depth = 0
        self._at_line_start = True
        try:
            fn(item)
            return "".join(self._parts)
        finally:
            self._parts = saved_parts
            self._depth = saved_depth
            self._at_line_start = saved_at_line_start

    def _emit_clause_body(
        self,
        items: Sequence[Any],
        *,
        visit: Callable[[Any], None] | None = None,
    ) -> None:
        """Emit a list of items: inline if they fit within the line budget, multiline otherwise."""
        if not items:
            return
        if self._fits_inline(items, visit=visit):
            self._emit(" ")
            self._emit_inline_list(items, visit=visit)
        else:
            self._newline()
            self._indent()
            self._emit_multiline_list(items, visit=visit)
            self._dedent()

    def _emit_inline_list(self, items: Sequence[Any], *, visit: Callable[[Any], None] | None = None) -> None:
        """Emit items separated by ``', '``.  Uses *visit* (default ``_visit_node``) per item."""
        fn = visit or self._visit_node
        for i, item in enumerate(items):
            if i > 0:
                self._emit(", ")
            fn(item)

    def _emit_multiline_list(self, items: Sequence[Any], *, visit: Callable[[Any], None] | None = None) -> None:
        r"""Emit items separated by ``',\n'``.  Uses *visit* (default ``_visit_node``) per item."""
        fn = visit or self._visit_node
        for i, item in enumerate(items):
            if i > 0:
                self._emit(",")
                self._newline()
            fn(item)

    def _emit_string_or_visit(self, node: Any, *, quote: bool = False) -> None:
        """If *node* unwraps to a String, emit its sval (optionally quoted); else visit."""
        inner = unwrap_node(node)
        if isinstance(inner, pb.String):
            self._emit(quote_ident(inner.sval) if quote else inner.sval)
        else:
            self._visit_node(node)

    # ── Node helpers ──────────────────────────────────────────────

    def _fmt(self, node: Message) -> str:
        """Format a node and return its string representation."""
        saved_parts = self._parts
        saved_depth = self._depth
        saved_at_line_start = self._at_line_start
        self._parts = []
        self._depth = 0
        self._at_line_start = True
        try:
            self.visit(node)
            return "".join(self._parts)
        finally:
            self._parts = saved_parts
            self._depth = saved_depth
            self._at_line_start = saved_at_line_start

    def _visit_node(self, node: Message) -> None:
        """Visit a node in the current output context."""
        self.visit(node)

    def _visit_expr(self, parent: Message, child: Message, *, side: Side | None = None) -> None:
        """Visit a child expression, wrapping in parens when operator precedence requires it."""
        if needs_parens(parent, child, side=side):
            self._emit("(")
            self._visit_node(child)
            self._emit(")")
        else:
            self._visit_node(child)

    def _deparse_node(self, node: Message) -> str:
        """Deparse a single node via libpg_query as a fallback."""
        tree = pb.ParseResult()
        raw = tree.stmts.add()
        snake = pascal_to_snake(type(node).DESCRIPTOR.name)
        getattr(raw.stmt, snake).CopyFrom(node)
        return deparse(tree)

    # ── Fallback ──────────────────────────────────────────────────

    def generic_visit(self, node: Message) -> None:  # pyright: ignore[reportImplicitOverride]  # type: ignore[override]
        try:
            text = self._deparse_node(node)
            self._emit(text)
        except Exception:
            super().generic_visit(node)

    # ── Expression visitors ───────────────────────────────────────

    def visit_A_Const(self, node: pb.A_Const) -> None:
        if node.isnull:
            self._emit("NULL")
        elif node.HasField("ival"):
            self._emit(str(node.ival.ival))
        elif node.HasField("fval"):
            self._emit(node.fval.fval)
        elif node.HasField("boolval"):
            self._emit("TRUE" if node.boolval.boolval else "FALSE")
        elif node.HasField("sval"):
            escaped = node.sval.sval.replace("'", "''")
            self._emit(f"'{escaped}'")
        elif node.HasField("bsval"):
            self._emit(node.bsval.bsval)

    def visit_ColumnRef(self, node: pb.ColumnRef) -> None:
        parts: list[str] = []
        for field_node in node.fields:
            inner = unwrap_node(field_node)
            if isinstance(inner, pb.String):
                parts.append(quote_ident(inner.sval))
            elif isinstance(inner, pb.A_Star):
                parts.append("*")
        self._emit(".".join(parts))

    def visit_A_Expr(self, node: pb.A_Expr) -> None:
        op_name = ""
        if node.name:
            op_name = cast("pb.String", unwrap_node(node.name[0])).sval

        kind = node.kind

        if kind == pb.AEXPR_OP:
            if node.HasField("lexpr"):
                self._visit_expr(node, node.lexpr, side=Side.LEFT)
                self._emit(f" {op_name} ")
                self._visit_expr(node, node.rexpr, side=Side.RIGHT)
            else:
                # Unary prefix operator
                self._emit(f"{op_name} ")
                self._visit_expr(node, node.rexpr)

        elif kind == pb.AEXPR_IN:
            self._visit_expr(node, node.lexpr, side=Side.LEFT)
            # op_name is "=" for IN, "<>" for NOT IN in the AST
            in_kw = "NOT IN" if op_name == "<>" else "IN"
            self._emit(f" {in_kw} (")
            inner = unwrap_node(node.rexpr)
            if isinstance(inner, pb.List):
                for i, item in enumerate(inner.items):
                    if i > 0:
                        self._emit(", ")
                    self._visit_node(item)
            else:
                self._visit_node(node.rexpr)
            self._emit(")")

        elif kind in (pb.AEXPR_LIKE, pb.AEXPR_ILIKE):
            self._visit_expr(node, node.lexpr, side=Side.LEFT)
            kw = "LIKE" if kind == pb.AEXPR_LIKE else "ILIKE"
            self._emit(f" {kw} ")
            self._visit_expr(node, node.rexpr, side=Side.RIGHT)

        elif kind in (pb.AEXPR_BETWEEN, pb.AEXPR_NOT_BETWEEN):
            self._visit_expr(node, node.lexpr, side=Side.LEFT)
            kw = "BETWEEN" if kind == pb.AEXPR_BETWEEN else "NOT BETWEEN"
            self._emit(f" {kw} ")
            args = unwrap_node(node.rexpr)
            if isinstance(args, pb.List) and len(args.items) == 2:
                self._visit_node(args.items[0])
                self._emit(" AND ")
                self._visit_node(args.items[1])
            else:
                self._visit_node(node.rexpr)

        elif kind == pb.AEXPR_DISTINCT:
            self._visit_node(node.lexpr)
            self._emit(" IS DISTINCT FROM ")
            self._visit_node(node.rexpr)

        elif kind == pb.AEXPR_NOT_DISTINCT:
            self._visit_node(node.lexpr)
            self._emit(" IS NOT DISTINCT FROM ")
            self._visit_node(node.rexpr)

        elif kind == pb.AEXPR_NULLIF:
            self._emit("NULLIF(")
            self._visit_node(node.lexpr)
            self._emit(", ")
            self._visit_node(node.rexpr)
            self._emit(")")

        elif kind in (pb.AEXPR_OP_ANY, pb.AEXPR_OP_ALL):
            self._visit_expr(node, node.lexpr, side=Side.LEFT)
            quantifier = "ANY" if kind == pb.AEXPR_OP_ANY else "ALL"
            self._emit(f" {op_name} {quantifier}(")
            self._visit_node(node.rexpr)
            self._emit(")")

        elif kind in (pb.AEXPR_SIMILAR, pb.AEXPR_BETWEEN_SYM, pb.AEXPR_NOT_BETWEEN_SYM):
            # Fallback for rare expression kinds
            text = self._deparse_node(node)
            self._emit(text)

        else:
            text = self._deparse_node(node)
            self._emit(text)

    def visit_BoolExpr(self, node: pb.BoolExpr) -> None:
        if node.boolop == pb.NOT_EXPR:
            self._emit("NOT ")
            child = node.args[0]
            if needs_parens(node, child):
                self._emit("(")
                prev = self._in_clause_context
                self._in_clause_context = False
                self._visit_node(child)
                self._in_clause_context = prev
                self._emit(")")
            else:
                self._visit_node(child)
            return

        op = "AND" if node.boolop == pb.AND_EXPR else "OR"
        if self._in_clause_context:
            for i, arg in enumerate(node.args):
                if i > 0:
                    self._newline()
                    self._emit(f"{op} ")
                if needs_parens(node, arg):
                    self._emit("(")
                    prev = self._in_clause_context
                    self._in_clause_context = False
                    self._visit_node(arg)
                    self._in_clause_context = prev
                    self._emit(")")
                else:
                    self._visit_node(arg)
        else:
            for i, arg in enumerate(node.args):
                if i > 0:
                    self._emit(f" {op} ")
                if needs_parens(node, arg):
                    self._emit("(")
                    self._visit_node(arg)
                    self._emit(")")
                else:
                    self._visit_node(arg)

    def visit_FuncCall(self, node: pb.FuncCall) -> None:
        name_parts = [cast("pb.String", unwrap_node(n)).sval for n in node.funcname]
        display_parts = name_parts[1:] if len(name_parts) > 1 and name_parts[0] == "pg_catalog" else name_parts
        self._emit(".".join(display_parts))
        self._emit("(")
        if node.agg_star:
            self._emit("*")
        else:
            if node.agg_distinct:
                self._emit("DISTINCT ")
            self._emit_inline_list(node.args)
            if node.agg_order:
                self._emit(" ORDER BY ")
                self._emit_inline_list(node.agg_order)
        self._emit(")")
        if node.HasField("agg_filter"):
            self._emit(" FILTER (WHERE ")
            self._visit_node(node.agg_filter)
            self._emit(")")
        if node.HasField("over"):
            self._emit(" OVER ")
            self._visit_window_def(node.over)

    def _visit_window_def(self, wdef: pb.WindowDef) -> None:
        if wdef.name:
            self._emit(wdef.name)
            return
        if wdef.refname:
            self._emit(f"({wdef.refname})")
            return
        self._emit("(")
        parts_emitted = False
        if wdef.partition_clause:
            self._emit("PARTITION BY ")
            self._emit_inline_list(wdef.partition_clause)
            parts_emitted = True
        if wdef.order_clause:
            if parts_emitted:
                self._emit(" ")
            self._emit("ORDER BY ")
            self._emit_inline_list(wdef.order_clause)
            parts_emitted = True
        if wdef.frame_options & FRAMEOPTION_NONDEFAULT:
            if parts_emitted:
                self._emit(" ")
            self._visit_window_frame(wdef)
        self._emit(")")

    def _visit_window_frame(self, wdef: pb.WindowDef) -> None:
        fopts = wdef.frame_options
        # Mode
        if fopts & FRAMEOPTION_ROWS:
            self._emit("ROWS")
        elif fopts & FRAMEOPTION_GROUPS:
            self._emit("GROUPS")
        else:
            self._emit("RANGE")

        has_between = bool(fopts & FRAMEOPTION_BETWEEN)
        if has_between:
            self._emit(" BETWEEN ")
        else:
            self._emit(" ")

        # Start bound
        if fopts & FRAMEOPTION_START_UNBOUNDED_PRECEDING:
            self._emit("UNBOUNDED PRECEDING")
        elif fopts & FRAMEOPTION_START_CURRENT_ROW:
            self._emit("CURRENT ROW")
        elif fopts & FRAMEOPTION_START_OFFSET_PRECEDING:
            self._visit_node(wdef.start_offset)
            self._emit(" PRECEDING")
        elif fopts & FRAMEOPTION_START_OFFSET_FOLLOWING:
            self._visit_node(wdef.start_offset)
            self._emit(" FOLLOWING")

        if has_between:
            self._emit(" AND ")
            # End bound
            if fopts & FRAMEOPTION_END_UNBOUNDED_FOLLOWING:
                self._emit("UNBOUNDED FOLLOWING")
            elif fopts & FRAMEOPTION_END_CURRENT_ROW:
                self._emit("CURRENT ROW")
            elif fopts & FRAMEOPTION_END_OFFSET_PRECEDING:
                self._visit_node(wdef.end_offset)
                self._emit(" PRECEDING")
            elif fopts & FRAMEOPTION_END_OFFSET_FOLLOWING:
                self._visit_node(wdef.end_offset)
                self._emit(" FOLLOWING")
            elif fopts & FRAMEOPTION_END_UNBOUNDED_PRECEDING:
                self._emit("UNBOUNDED PRECEDING")

        # EXCLUDE options
        if fopts & FRAMEOPTION_EXCLUDE_CURRENT_ROW:
            self._emit(" EXCLUDE CURRENT ROW")
        elif fopts & FRAMEOPTION_EXCLUDE_GROUP:
            self._emit(" EXCLUDE GROUP")
        elif fopts & FRAMEOPTION_EXCLUDE_TIES:
            self._emit(" EXCLUDE TIES")

    def visit_TypeCast(self, node: pb.TypeCast) -> None:
        self._visit_expr(node, node.arg, side=Side.LEFT)
        self._emit("::")
        self._visit_type_name(node.type_name)

    def _visit_type_name(self, tn: pb.TypeName) -> None:
        names = [cast("pb.String", unwrap_node(n)).sval for n in tn.names]
        # Filter out 'pg_catalog' schema prefix for built-in types
        display_names = [n for n in names if n != "pg_catalog"]
        type_str = ".".join(display_names)
        type_str = TYPE_MAP.get(type_str, type_str)
        self._emit(type_str)
        if tn.typmods:
            self._emit("(")
            self._emit_inline_list(tn.typmods)
            self._emit(")")
        if tn.array_bounds:
            for _ in tn.array_bounds:
                self._emit("[]")

    def visit_TypeName(self, node: pb.TypeName) -> None:
        self._visit_type_name(node)

    def visit_CaseExpr(self, node: pb.CaseExpr) -> None:
        self._emit("CASE")
        if node.HasField("arg"):
            self._emit(" ")
            self._visit_node(node.arg)
        self._newline()
        self._indent()
        for when_node in node.args:
            self._visit_node(when_node)
        if node.HasField("defresult"):
            self._emit("ELSE ")
            self._visit_node(node.defresult)
            self._newline()
        self._dedent()
        self._emit("END")

    def visit_CaseWhen(self, node: pb.CaseWhen) -> None:
        self._emit("WHEN ")
        self._visit_node(node.expr)
        self._emit(" THEN ")
        self._visit_node(node.result)
        self._newline()

    def visit_SubLink(self, node: pb.SubLink) -> None:
        stype = node.sub_link_type
        if stype == pb.EXISTS_SUBLINK:
            self._emit("EXISTS (")
            self._newline()
            self._indent()
            self._visit_node(node.subselect)
            self._newline()
            self._dedent()
            self._emit(")")
        elif stype in (pb.ANY_SUBLINK, pb.ALL_SUBLINK):
            quantifier = "ANY" if stype == pb.ANY_SUBLINK else "ALL"
            self._visit_node(node.testexpr)
            op = cast("pb.String", unwrap_node(node.oper_name[0])).sval if node.oper_name else "="
            self._emit(f" {op} {quantifier}(")
            self._newline()
            self._indent()
            self._visit_node(node.subselect)
            self._newline()
            self._dedent()
            self._emit(")")
        elif stype == pb.EXPR_SUBLINK:
            self._emit("(")
            self._newline()
            self._indent()
            self._visit_node(node.subselect)
            self._newline()
            self._dedent()
            self._emit(")")
        else:
            # ROWCOMPARE, MULTIEXPR, ARRAY, CTE — fallback
            text = self._deparse_node(node)
            self._emit(text)

    def visit_NullTest(self, node: pb.NullTest) -> None:
        self._visit_expr(node, node.arg, side=Side.LEFT)
        if node.nulltesttype == pb.IS_NULL:
            self._emit(" IS NULL")
        else:
            self._emit(" IS NOT NULL")

    def visit_BooleanTest(self, node: pb.BooleanTest) -> None:
        self._visit_expr(node, node.arg, side=Side.LEFT)
        _map = {
            pb.IS_TRUE: " IS TRUE",
            pb.IS_NOT_TRUE: " IS NOT TRUE",
            pb.IS_FALSE: " IS FALSE",
            pb.IS_NOT_FALSE: " IS NOT FALSE",
            pb.IS_UNKNOWN: " IS UNKNOWN",
            pb.IS_NOT_UNKNOWN: " IS NOT UNKNOWN",
        }
        self._emit(_map.get(node.booltesttype, ""))

    def visit_CoalesceExpr(self, node: pb.CoalesceExpr) -> None:
        self._emit("COALESCE(")
        self._emit_inline_list(node.args)
        self._emit(")")

    def visit_MinMaxExpr(self, node: pb.MinMaxExpr) -> None:
        func = "GREATEST" if node.op == pb.IS_GREATEST else "LEAST"
        self._emit(f"{func}(")
        self._emit_inline_list(node.args)
        self._emit(")")

    def visit_ParamRef(self, node: pb.ParamRef) -> None:
        if node.number > 0:
            self._emit(f"${node.number}")
        else:
            self._emit("$0")

    def visit_A_Star(self, _node: pb.A_Star) -> None:
        self._emit("*")

    def visit_A_Indirection(self, node: pb.A_Indirection) -> None:
        self._visit_node(node.arg)
        for ind in node.indirection:
            inner = unwrap_node(ind)
            if isinstance(inner, pb.String):
                self._emit(f".{inner.sval}")
            elif isinstance(inner, pb.A_Indices):
                self._emit("[")
                if inner.HasField("lidx"):
                    self._visit_node(inner.lidx)
                    self._emit(":")
                if inner.HasField("uidx"):
                    self._visit_node(inner.uidx)
                self._emit("]")
            else:
                self._emit(".")
                self._visit_node(ind)

    def visit_A_ArrayExpr(self, node: pb.A_ArrayExpr) -> None:
        self._emit("ARRAY[")
        self._emit_inline_list(node.elements)
        self._emit("]")

    # ── SELECT statement ──────────────────────────────────────────

    def visit_SelectStmt(self, node: pb.SelectStmt) -> None:
        # Set operations (UNION / INTERSECT / EXCEPT)
        if node.op != pb.SETOP_NONE:
            self._visit_node(node.larg)
            self._newline()
            op_map = {
                pb.SETOP_UNION: "UNION",
                pb.SETOP_INTERSECT: "INTERSECT",
                pb.SETOP_EXCEPT: "EXCEPT",
            }
            op_str = op_map.get(node.op, "UNION")
            if node.all:
                op_str += " ALL"
            self._emit(op_str)
            self._newline()
            self._visit_node(node.rarg)
            return

        # VALUES list (standalone VALUES clause)
        if node.values_lists:
            self._emit("VALUES")
            self._newline()
            self._indent()
            for i, vals_node in enumerate(node.values_lists):
                if i > 0:
                    self._emit(",")
                    self._newline()
                vals = unwrap_node(vals_node)
                self._emit("(")
                if isinstance(vals, pb.List):
                    for j, v in enumerate(vals.items):
                        if j > 0:
                            self._emit(", ")
                        self._visit_node(v)
                self._emit(")")
            self._dedent()
            return

        # WITH clause
        if node.HasField("with_clause"):
            self._visit_with_clause(node.with_clause)

        # SELECT [DISTINCT [ON (...)]]
        self._emit("SELECT")
        if node.distinct_clause:
            first = node.distinct_clause[0]
            if first.WhichOneof("node") is None:
                self._emit(" DISTINCT")
            else:
                self._emit(" DISTINCT ON (")
                self._emit_inline_list(node.distinct_clause)
                self._emit(")")

        # Target list — inline when items fit within the line budget
        self._emit_clause_body(
            node.target_list,
            visit=lambda t: self._visit_res_target(unwrap_node(t)),
        )

        # FROM — inline when a single non-join item
        if node.from_clause:
            self._newline()
            self._emit_from_clause("FROM", node.from_clause)

        # WHERE
        if node.HasField("where_clause"):
            self._emit_where(node.where_clause)

        # GROUP BY — inline when items fit within the line budget
        if node.group_clause:
            self._newline()
            self._emit("GROUP BY")
            self._emit_clause_body(node.group_clause)

        # HAVING — inline for simple expressions, multiline for AND/OR
        if node.HasField("having_clause"):
            self._emit_filter_clause("HAVING", node.having_clause)

        # ORDER BY — inline when items fit within the line budget
        if node.sort_clause:
            self._newline()
            self._emit("ORDER BY")
            self._emit_clause_body(node.sort_clause)

        # LIMIT — always inline (single scalar value)
        if node.HasField("limit_count"):
            self._newline()
            self._emit("LIMIT ")
            self._visit_node(node.limit_count)

        # OFFSET — always inline (single scalar value)
        if node.HasField("limit_offset"):
            self._newline()
            self._emit("OFFSET ")
            self._visit_node(node.limit_offset)

        # Locking (FOR UPDATE/SHARE/NO KEY UPDATE/KEY SHARE)
        for lock in node.locking_clause:
            lc = cast("pb.LockingClause", unwrap_node(lock))
            self._newline()
            strength_map = {
                pb.LCS_FORKEYSHARE: "FOR KEY SHARE",
                pb.LCS_FORSHARE: "FOR SHARE",
                pb.LCS_FORNOKEYUPDATE: "FOR NO KEY UPDATE",
                pb.LCS_FORUPDATE: "FOR UPDATE",
            }
            if lc.strength not in strength_map:
                msg = f"Unknown lock strength: {lc.strength}"
                raise ValueError(msg)
            self._emit(strength_map[lc.strength])
            if lc.locked_rels:
                self._emit(" OF ")
                self._emit_inline_list(lc.locked_rels)
            if lc.wait_policy == pb.LockWaitError:
                self._emit(" NOWAIT")
            elif lc.wait_policy == pb.LockWaitSkip:
                self._emit(" SKIP LOCKED")

    def _visit_res_target(self, node: Message) -> None:
        rt = cast("pb.ResTarget", node)
        self._visit_node(rt.val)
        if rt.name:
            self._emit(f" AS {rt.name}")

    def visit_ResTarget(self, node: pb.ResTarget) -> None:
        self._visit_res_target(node)

    # ── FROM clause helpers ───────────────────────────────────────

    def _visit_from_list(self, from_clause: Sequence[Any]) -> None:
        self._emit_multiline_list(from_clause, visit=lambda item: self._visit_node(unwrap_node(item)))

    def visit_RangeVar(self, node: pb.RangeVar) -> None:
        parts: list[str] = []
        if node.schemaname:
            parts.append(quote_ident(node.schemaname))
        parts.append(quote_ident(node.relname))
        self._emit(".".join(parts))
        if node.HasField("alias"):
            self._emit(f" {quote_ident(node.alias.aliasname)}")

    def visit_RangeSubselect(self, node: pb.RangeSubselect) -> None:
        if node.lateral:
            self._emit("LATERAL ")
        self._emit("(")
        self._newline()
        self._indent()
        self._visit_node(node.subquery)
        self._newline()
        self._dedent()
        self._emit(")")
        if node.HasField("alias"):
            self._emit(f" AS {quote_ident(node.alias.aliasname)}")
            if node.alias.colnames:
                self._emit_alias_colnames(node.alias.colnames)

    def visit_JoinExpr(self, node: pb.JoinExpr) -> None:
        self._visit_node(node.larg)
        self._newline()

        join_type_map = {
            pb.JOIN_INNER: "JOIN",
            pb.JOIN_LEFT: "LEFT JOIN",
            pb.JOIN_FULL: "FULL JOIN",
            pb.JOIN_RIGHT: "RIGHT JOIN",
        }
        join_kw = join_type_map.get(node.jointype, "JOIN")
        if node.is_natural:
            join_kw = f"NATURAL {join_kw}"
        elif node.jointype == pb.JOIN_INNER and not node.HasField("quals") and not node.using_clause:
            join_kw = "CROSS JOIN"

        self._emit(f"{join_kw} ")
        self._visit_node(node.rarg)

        if node.HasField("quals"):
            self._emit(" ON ")
            self._visit_node(node.quals)
        elif node.using_clause:
            self._emit(" USING (")
            self._emit_inline_list(node.using_clause, visit=self._emit_string_or_visit)
            self._emit(")")

    # ── WHERE expression helper ───────────────────────────────────

    def _visit_where_expr(self, node: Message) -> None:
        """Visit a WHERE/HAVING expression, putting AND/OR on separate lines."""
        prev = self._in_clause_context
        self._in_clause_context = True
        self._visit_node(node)
        self._in_clause_context = prev

    def _emit_filter_clause(self, keyword: str, expr: Message) -> None:
        """Emit a WHERE/HAVING-style clause.  Inline for simple expressions, multiline for AND/OR."""
        inner = unwrap_node(expr)
        is_compound = isinstance(inner, pb.BoolExpr) and inner.boolop in (pb.AND_EXPR, pb.OR_EXPR)
        self._newline()
        self._emit(keyword)
        if is_compound:
            self._newline()
            self._indent()
            self._visit_where_expr(expr)
            self._dedent()
        else:
            self._emit(" ")
            self._visit_node(expr)

    def _emit_where(self, where_clause: Message) -> None:
        """Emit a WHERE clause.  Inline for simple expressions, multiline for AND/OR."""
        self._emit_filter_clause("WHERE", where_clause)

    def _emit_from_clause(self, keyword: str, from_list: Sequence[Any]) -> None:
        """Emit a FROM/USING clause.  Inline when items fit in the line budget, multiline otherwise."""
        visit_fn: Callable[[Any], None] = lambda item: self._visit_node(unwrap_node(item))
        self._emit(keyword)
        if self._fits_inline(from_list, visit=visit_fn):
            self._emit(" ")
            self._emit_inline_list(from_list, visit=visit_fn)
        else:
            self._newline()
            self._indent()
            self._visit_from_list(from_list)
            self._dedent()

    def _emit_returning(self, returning: pb.ReturningClause) -> None:
        """Emit a RETURNING clause.  Inline when items fit in the line budget, multiline otherwise."""
        visit_fn: Callable[[Any], None] = lambda t: self._visit_res_target(unwrap_node(t))
        self._newline()
        self._emit("RETURNING")
        if returning.options:
            self._emit(" WITH (")
            self._emit_inline_list(returning.options, visit=self._emit_returning_option)
            self._emit(")")
        self._emit_clause_body(returning.exprs, visit=visit_fn)

    def _emit_returning_option(self, option: Any) -> None:
        """Emit a single ``OLD``/``NEW`` alias inside ``RETURNING WITH (...)``."""
        opt = unwrap_node(option)
        if not isinstance(opt, pb.ReturningOption):
            self._visit_node(opt)
            return
        keyword = "NEW" if opt.option == pb.RETURNING_OPTION_NEW else "OLD"
        self._emit(f"{keyword} AS {opt.value}")

    def _emit_alias_colnames(self, colnames: Sequence[Any]) -> None:
        """Emit parenthesised column-name list for an alias (quoted identifiers)."""
        self._emit("(")
        self._emit_inline_list(colnames, visit=lambda cn: self._emit_string_or_visit(cn, quote=True))
        self._emit(")")

    def _emit_set_clause(self, target_list: Sequence[Any]) -> None:
        """Emit a SET clause.  Inline when items fit in the line budget, multiline otherwise."""
        self._newline()
        self._emit("SET")
        self._emit_clause_body(target_list, visit=self._visit_set_assignment)

    def _visit_set_assignment(self, item: Any) -> None:
        """Emit a single ``col = expr`` assignment inside a SET clause."""
        rt = unwrap_node(item)
        if isinstance(rt, pb.ResTarget):
            self._emit(f"{rt.name} = ")
            self._visit_node(rt.val)
        else:
            self._visit_node(item)

    # ── ORDER BY ──────────────────────────────────────────────────

    def visit_SortBy(self, node: pb.SortBy) -> None:
        self._visit_node(node.node)
        if node.sortby_dir == pb.SORTBY_ASC:
            self._emit(" ASC")
        elif node.sortby_dir == pb.SORTBY_DESC:
            self._emit(" DESC")
        if node.sortby_nulls == pb.SORTBY_NULLS_FIRST:
            self._emit(" NULLS FIRST")
        elif node.sortby_nulls == pb.SORTBY_NULLS_LAST:
            self._emit(" NULLS LAST")

    # ── WITH / CTE ────────────────────────────────────────────────

    def _visit_with_clause(self, wc: pb.WithClause) -> None:
        self._emit("WITH")
        if wc.recursive:
            self._emit(" RECURSIVE")
        self._newline()
        self._indent()
        self._emit_multiline_list(wc.ctes, visit=lambda cte_node: self._visit_cte(unwrap_node(cte_node)))
        self._dedent()
        self._newline()

    def _visit_cte(self, node: Message) -> None:
        cte = cast("pb.CommonTableExpr", node)
        self._emit(f"{cte.ctename} AS (")
        self._newline()
        self._indent()
        self._visit_node(cte.ctequery)
        self._newline()
        self._dedent()
        self._emit(")")

    def visit_CommonTableExpr(self, node: pb.CommonTableExpr) -> None:
        self._visit_cte(node)

    # ── INSERT ────────────────────────────────────────────────────

    def visit_InsertStmt(self, node: pb.InsertStmt) -> None:
        if node.HasField("with_clause"):
            self._visit_with_clause(node.with_clause)

        self._emit("INSERT INTO ")
        self._visit_node(node.relation)

        if node.cols:
            self._emit(" (")
            for i, col in enumerate(node.cols):
                if i > 0:
                    self._emit(", ")
                rt = unwrap_node(col)
                if isinstance(rt, pb.ResTarget):
                    self._emit(rt.name)
                else:
                    self._visit_node(col)
            self._emit(")")

        if node.HasField("select_stmt"):
            self._newline()
            select = unwrap_node(node.select_stmt)
            self._visit_node(select)

        if node.HasField("on_conflict_clause"):
            self._newline()
            self._visit_on_conflict(node.on_conflict_clause)

        if node.HasField("returning_clause"):
            self._emit_returning(node.returning_clause)

    def _visit_on_conflict(self, oc: pb.OnConflictClause) -> None:
        self._emit("ON CONFLICT")
        if oc.HasField("infer"):
            if oc.infer.index_elems:
                self._emit(" (")
                self._emit_inline_list(oc.infer.index_elems)
                self._emit(")")
            elif oc.infer.conname:
                self._emit(f" ON CONSTRAINT {oc.infer.conname}")
        if oc.action == pb.ONCONFLICT_NOTHING:
            self._emit(" DO NOTHING")
        elif oc.action == pb.ONCONFLICT_UPDATE:
            self._emit(" DO UPDATE")
            self._emit_set_clause(oc.target_list)
            if oc.HasField("where_clause"):
                self._emit_where(oc.where_clause)

    # ── UPDATE ────────────────────────────────────────────────────

    def visit_UpdateStmt(self, node: pb.UpdateStmt) -> None:
        if node.HasField("with_clause"):
            self._visit_with_clause(node.with_clause)

        self._emit("UPDATE ")
        self._visit_node(node.relation)

        self._emit_set_clause(node.target_list)

        if node.from_clause:
            self._newline()
            self._emit_from_clause("FROM", node.from_clause)

        if node.HasField("where_clause"):
            self._emit_where(node.where_clause)

        if node.HasField("returning_clause"):
            self._emit_returning(node.returning_clause)

    # ── DELETE ────────────────────────────────────────────────────

    def visit_DeleteStmt(self, node: pb.DeleteStmt) -> None:
        if node.HasField("with_clause"):
            self._visit_with_clause(node.with_clause)

        self._emit("DELETE FROM ")
        self._visit_node(node.relation)

        if node.using_clause:
            self._newline()
            self._emit_from_clause("USING", node.using_clause)

        if node.HasField("where_clause"):
            self._emit_where(node.where_clause)

        if node.HasField("returning_clause"):
            self._emit_returning(node.returning_clause)

    # ── CREATE TABLE ──────────────────────────────────────────────

    def visit_CreateStmt(self, node: pb.CreateStmt) -> None:
        self._emit("CREATE TABLE ")
        if node.if_not_exists:
            self._emit("IF NOT EXISTS ")
        self._visit_node(node.relation)
        self._emit(" (")
        self._newline()
        self._indent()
        all_elts = list(node.table_elts) + list(node.constraints)
        for i, elt in enumerate(all_elts):
            if i > 0:
                self._emit(",")
                self._newline()
            inner = unwrap_node(elt)
            if isinstance(inner, pb.ColumnDef):
                self._visit_column_def(inner)
            elif isinstance(inner, pb.Constraint):
                self._visit_constraint(inner)
            else:
                self._visit_node(elt)
        self._newline()
        self._dedent()
        self._emit(")")
        if node.inh_relations:
            self._emit(" INHERITS (")
            self._emit_inline_list(node.inh_relations)
            self._emit(")")

    def _visit_column_def(self, node: pb.ColumnDef) -> None:
        self._emit(f"{node.colname} ")
        self._visit_type_name(node.type_name)
        for cons in node.constraints:
            inner = unwrap_node(cons)
            if isinstance(inner, pb.Constraint):
                self._emit(" ")
                self._visit_inline_constraint(inner)

    def _visit_inline_constraint(self, node: pb.Constraint) -> None:
        contype = node.contype
        if contype == pb.CONSTR_NOTNULL:
            self._emit("NOT NULL")
        elif contype == pb.CONSTR_NULL:
            self._emit("NULL")
        elif contype == pb.CONSTR_DEFAULT:
            self._emit("DEFAULT ")
            if node.HasField("raw_expr"):
                self._visit_node(node.raw_expr)
        elif contype == pb.CONSTR_CHECK:
            self._emit("CHECK (")
            if node.HasField("raw_expr"):
                self._visit_node(node.raw_expr)
            self._emit(")")
        elif contype == pb.CONSTR_PRIMARY:
            self._emit("PRIMARY KEY")
        elif contype == pb.CONSTR_UNIQUE:
            self._emit("UNIQUE")
        elif contype == pb.CONSTR_FOREIGN:
            self._emit("REFERENCES ")
            if node.HasField("pktable"):
                self._visit_node(node.pktable)
            if node.pk_attrs:
                self._emit(" (")
                self._emit_inline_list(node.pk_attrs, visit=self._emit_string_or_visit)
                self._emit(")")
        elif contype == pb.CONSTR_IDENTITY:
            if node.generated_when == "d":
                self._emit("GENERATED BY DEFAULT AS IDENTITY")
            else:
                self._emit("GENERATED ALWAYS AS IDENTITY")
        else:
            # Fallback for other constraint types
            pass

    def _visit_constraint(self, node: pb.Constraint) -> None:
        """Visit a table-level constraint."""
        if node.conname:
            self._emit(f"CONSTRAINT {node.conname} ")
        contype = node.contype
        if contype in (pb.CONSTR_PRIMARY, pb.CONSTR_UNIQUE):
            kw = "PRIMARY KEY" if contype == pb.CONSTR_PRIMARY else "UNIQUE"
            self._emit(f"{kw} (")
            self._emit_inline_list(node.keys, visit=self._emit_string_or_visit)
            self._emit(")")
        elif contype == pb.CONSTR_CHECK:
            self._emit("CHECK (")
            if node.HasField("raw_expr"):
                self._visit_node(node.raw_expr)
            self._emit(")")
        elif contype == pb.CONSTR_FOREIGN:
            self._emit("FOREIGN KEY (")
            self._emit_inline_list(node.fk_attrs, visit=self._emit_string_or_visit)
            self._emit(") REFERENCES ")
            if node.HasField("pktable"):
                self._visit_node(node.pktable)
            if node.pk_attrs:
                self._emit(" (")
                self._emit_inline_list(node.pk_attrs, visit=self._emit_string_or_visit)
                self._emit(")")
        else:
            text = self._deparse_node(node)
            self._emit(text)

    # ── CREATE INDEX ──────────────────────────────────────────────

    def visit_IndexStmt(self, node: pb.IndexStmt) -> None:
        self._emit("CREATE ")
        if node.unique:
            self._emit("UNIQUE ")
        self._emit("INDEX ")
        if node.concurrent:
            self._emit("CONCURRENTLY ")
        if node.if_not_exists:
            self._emit("IF NOT EXISTS ")
        if node.idxname:
            self._emit(f"{node.idxname} ")
        self._emit("ON ")
        self._visit_node(node.relation)
        if node.access_method and node.access_method != "btree":
            self._emit(f" USING {node.access_method}")
        self._emit(" (")
        self._emit_inline_list(node.index_params)
        self._emit(")")
        if node.HasField("where_clause"):
            self._emit_where(node.where_clause)

    def visit_IndexElem(self, node: pb.IndexElem) -> None:
        if node.name:
            self._emit(node.name)
        elif node.HasField("expr"):
            self._visit_node(node.expr)
        if node.ordering == pb.SORTBY_ASC:
            self._emit(" ASC")
        elif node.ordering == pb.SORTBY_DESC:
            self._emit(" DESC")
        if node.nulls_ordering == pb.SORTBY_NULLS_FIRST:
            self._emit(" NULLS FIRST")
        elif node.nulls_ordering == pb.SORTBY_NULLS_LAST:
            self._emit(" NULLS LAST")

    # ── CREATE VIEW ───────────────────────────────────────────────

    def visit_ViewStmt(self, node: pb.ViewStmt) -> None:
        self._emit("CREATE ")
        if node.replace:
            self._emit("OR REPLACE ")
        self._emit("VIEW ")
        self._visit_node(node.view)
        if node.aliases:
            self._emit(" (")
            self._emit_inline_list(node.aliases, visit=self._emit_string_or_visit)
            self._emit(")")
        self._emit(" AS")
        self._newline()
        self._visit_node(node.query)

    # ── ALTER TABLE ───────────────────────────────────────────────

    def visit_AlterTableStmt(self, node: pb.AlterTableStmt) -> None:
        obj_type = "TABLE"
        if node.objtype == pb.OBJECT_INDEX:
            obj_type = "INDEX"
        elif node.objtype == pb.OBJECT_VIEW:
            obj_type = "VIEW"
        elif node.objtype == pb.OBJECT_SEQUENCE:
            obj_type = "SEQUENCE"

        self._emit(f"ALTER {obj_type} ")
        if node.missing_ok:
            self._emit("IF EXISTS ")
        self._visit_node(node.relation)

        for i, cmd_node in enumerate(node.cmds):
            if i > 0:
                self._emit(",")
            self._newline()
            self._indent()
            cmd = unwrap_node(cmd_node)
            self._visit_alter_table_cmd(cmd)
            self._dedent()

    def _visit_alter_table_cmd(self, node: Message) -> None:
        cmd = cast("pb.AlterTableCmd", node)
        subtype = cmd.subtype
        if subtype == pb.AT_AddColumn:
            self._emit("ADD COLUMN ")
            if cmd.HasField("def"):
                inner = unwrap_node(getattr(cmd, "def"))
                if isinstance(inner, pb.ColumnDef):
                    self._visit_column_def(inner)
                else:
                    self._visit_node(inner)
            elif cmd.name:
                self._emit(cmd.name)
        elif subtype == pb.AT_DropColumn:
            self._emit(f"DROP COLUMN {cmd.name}")
            if cmd.behavior == pb.DROP_CASCADE:
                self._emit(" CASCADE")
        elif subtype == pb.AT_AlterColumnType:
            self._emit(f"ALTER COLUMN {cmd.name} TYPE ")
            if cmd.HasField("def"):
                inner = unwrap_node(getattr(cmd, "def"))
                if isinstance(inner, pb.ColumnDef):
                    self._visit_type_name(inner.type_name)
                    if inner.HasField("raw_default"):
                        self._emit(" USING ")
                        self._visit_node(inner.raw_default)
                else:
                    self._visit_node(inner)
        elif subtype == pb.AT_ColumnDefault:
            self._emit(f"ALTER COLUMN {cmd.name}")
            # Has a def field → SET DEFAULT; otherwise DROP DEFAULT
            self._emit(" SET DEFAULT" if cmd.HasField("def") else " DROP DEFAULT")
        elif subtype == pb.AT_SetNotNull:
            self._emit(f"ALTER COLUMN {cmd.name} SET NOT NULL")
        elif subtype == pb.AT_DropNotNull:
            self._emit(f"ALTER COLUMN {cmd.name} DROP NOT NULL")
        elif subtype == pb.AT_AddConstraint:
            self._emit("ADD ")
            if cmd.HasField("def"):
                inner = unwrap_node(getattr(cmd, "def"))
                if isinstance(inner, pb.Constraint):
                    self._visit_constraint(inner)
                else:
                    self._visit_node(inner)
        else:
            # Fallback: deparse the whole ALTER TABLE statement
            text = self._deparse_node(cmd)
            self._emit(text)

    # ── DROP ──────────────────────────────────────────────────────

    def visit_DropStmt(self, node: pb.DropStmt) -> None:
        obj_type_map = {
            pb.OBJECT_TABLE: "TABLE",
            pb.OBJECT_INDEX: "INDEX",
            pb.OBJECT_VIEW: "VIEW",
            pb.OBJECT_SEQUENCE: "SEQUENCE",
            pb.OBJECT_SCHEMA: "SCHEMA",
            pb.OBJECT_TYPE: "TYPE",
            pb.OBJECT_FUNCTION: "FUNCTION",
            pb.OBJECT_MATVIEW: "MATERIALIZED VIEW",
        }
        obj_type = obj_type_map.get(node.remove_type, "TABLE")
        self._emit(f"DROP {obj_type} ")
        if node.missing_ok:
            self._emit("IF EXISTS ")
        for i, obj_node in enumerate(node.objects):
            if i > 0:
                self._emit(", ")
            inner = unwrap_node(obj_node)
            if isinstance(inner, pb.List):
                # Multi-part name like schema.table
                parts = [cast("pb.String", unwrap_node(n)).sval for n in inner.items]
                self._emit(".".join(parts))
            elif isinstance(inner, pb.String):
                self._emit(inner.sval)
            else:
                self._visit_node(obj_node)
        if node.behavior == pb.DROP_CASCADE:
            self._emit(" CASCADE")
        elif node.behavior == pb.DROP_RESTRICT:
            self._emit(" RESTRICT")

    # ── Misc helpers ──────────────────────────────────────────────

    def visit_String(self, node: pb.String) -> None:
        self._emit(node.sval)

    def visit_Integer(self, node: pb.Integer) -> None:
        self._emit(str(node.ival))

    def visit_Float(self, node: pb.Float) -> None:
        self._emit(node.fval)

    def visit_RangeFunction(self, node: pb.RangeFunction) -> None:
        if node.lateral:
            self._emit("LATERAL ")
        for func_item in node.functions:
            inner = unwrap_node(func_item)
            if isinstance(inner, pb.List) and inner.items:
                self._visit_node(inner.items[0])
            else:
                self._visit_node(func_item)
        if node.HasField("alias"):
            self._emit(f" AS {quote_ident(node.alias.aliasname)}")
            if node.alias.colnames:
                self._emit_alias_colnames(node.alias.colnames)

    def visit_ColumnDef(self, node: pb.ColumnDef) -> None:
        self._visit_column_def(node)

    # ── GroupingSet ───────────────────────────────────────────────

    def visit_GroupingSet(self, node: pb.GroupingSet) -> None:
        kind = node.kind
        if kind == pb.GROUPING_SET_EMPTY:
            self._emit("()")
        elif kind == pb.GROUPING_SET_SIMPLE:
            self._emit_inline_list(node.content)
        elif kind in GROUPING_SET_KW:
            self._emit(GROUPING_SET_KW[kind])
            self._emit_inline_list(node.content)
            self._emit(")")

    # ── RangeTableSample ─────────────────────────────────────────

    def visit_RangeTableSample(self, node: pb.RangeTableSample) -> None:
        self._visit_node(node.relation)
        self._emit(" TABLESAMPLE ")
        method_parts = [cast("pb.String", unwrap_node(m)).sval for m in node.method]
        self._emit(".".join(method_parts))
        self._emit("(")
        self._emit_inline_list(node.args)
        self._emit(")")
        if node.HasField("repeatable"):
            self._emit(" REPEATABLE(")
            self._visit_node(node.repeatable)
            self._emit(")")

    # ── RowExpr ──────────────────────────────────────────────────

    def visit_RowExpr(self, node: pb.RowExpr) -> None:
        if node.row_format == pb.COERCE_EXPLICIT_CALL:
            self._emit("ROW(")
        else:
            self._emit("(")
        self._emit_inline_list(node.args)
        self._emit(")")
