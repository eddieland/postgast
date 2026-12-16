"""Objects that a DDL statement depends on.

``statement_dependencies`` reads a parse tree and returns, for each statement, the relations, functions, and types that
the statement uses. A migration tool can use the result to order statements, so that each object exists before another
statement uses it. The database catalog stays the final check: the parse tree does not show which names are built-in
functions or which relations a PL/pgSQL body reads.
"""

from __future__ import annotations

import typing
from typing import TYPE_CHECKING, Final

from postgast.errors import PgQueryError
from postgast.parse import parse
from postgast.pg_query_pb2 import (
    CommonTableExpr,
    CompositeTypeStmt,
    CreateFunctionStmt,
    CreateSeqStmt,
    CreateStmt,
    CreateTableAsStmt,
    CreateTrigStmt,
    FuncCall,
    RangeVar,
    TypeName,
    ViewStmt,
)
from postgast.walk import walk

if TYPE_CHECKING:
    from collections.abc import Iterable
    from collections.abc import Set as AbstractSet

    from google.protobuf.message import Message

    from postgast.pg_query_pb2 import Node, ParseResult


class ObjectRef(typing.NamedTuple):
    """A reference to a schema object by name.

    Attributes:
        schema: Schema name, or ``None`` when the SQL text does not qualify the name.
        name: Object name.
    """

    schema: str | None
    name: str


class StatementDependencies(typing.NamedTuple):
    """The objects that one statement uses.

    Each tuple holds unique references in the order that the statement names them. The object that the statement
    creates is not in the result.

    Attributes:
        node_name: The protobuf oneof field name of the statement (for example ``"view_stmt"``).
        relations: Tables, views, materialized views, and sequences. This includes sequences in ``nextval()``,
            ``currval()``, and ``setval()`` calls, and tables in ``%TYPE`` references.
        functions: Functions that the statement calls, including trigger functions. Names that the parser qualifies
            with ``pg_catalog`` are not in the result. Unqualified built-in functions such as ``now()`` are in it.
        types: Types that the statement uses in columns, casts, parameters, and return values. Built-in types are not
            in the result.
        notes: Parts of the statement that the helper did not read, for example a PL/pgSQL function body.
    """

    node_name: str
    relations: tuple[ObjectRef, ...]
    functions: tuple[ObjectRef, ...]
    types: tuple[ObjectRef, ...]
    notes: tuple[str, ...]


def statement_dependencies(tree: ParseResult) -> list[StatementDependencies]:
    """Return the relations, functions, and types that each statement in a parse tree uses.

    The result has one entry for each statement, in order. A statement that uses an object depends on it: the object
    must exist before the statement runs.

    The helper reads the body of a ``LANGUAGE sql`` function, both as a ``BEGIN ATOMIC`` block and as a string. It does
    not read bodies in other languages, such as PL/pgSQL. A note then names the language.

    Limits:

    - A CTE name hides a relation with the same unqualified name in the whole statement, also outside the scope of the
      ``WITH`` clause.
    - The helper does not resolve the search path, so an unqualified name has ``schema=None``.
    - A name in a string, such as ``EXECUTE 'SELECT * FROM t'``, is not a reference. The sequence name in a
      ``nextval('s')`` call is the exception.

    Args:
        tree: A ``ParseResult`` from :func:`~postgast.parse`.

    Returns:
        One :class:`StatementDependencies` for each statement in *tree*.

    Example:
        >>> from postgast import parse, statement_dependencies
        >>> sql = "CREATE VIEW v AS WITH c AS (SELECT 1) SELECT * FROM c JOIN public.users ON true"
        >>> [result] = statement_dependencies(parse(sql))
        >>> result.relations
        (ObjectRef(schema='public', name='users'),)
    """
    results: list[StatementDependencies] = []
    for raw in tree.stmts:
        stmt = raw.stmt
        node_name = stmt.WhichOneof("node") or ""
        collector = _Collector(_created_objects(stmt))
        collector.collect(stmt)
        results.append(
            StatementDependencies(
                node_name=node_name,
                relations=tuple(collector.relations),
                functions=tuple(collector.functions),
                types=tuple(collector.types),
                notes=tuple(collector.notes),
            )
        )
    return results


#: Names of built-in types that the parser does not qualify with ``pg_catalog``. A type with one of these names and no
#: schema is not a dependency.
_BUILTIN_TYPES: Final[frozenset[str]] = frozenset({
    "aclitem",
    "any",
    "anyarray",
    "anycompatible",
    "anycompatiblearray",
    "anycompatiblemultirange",
    "anycompatiblenonarray",
    "anycompatiblerange",
    "anyelement",
    "anyenum",
    "anymultirange",
    "anynonarray",
    "anyrange",
    "bigserial",
    "bit",
    "bool",
    "box",
    "bpchar",
    "bytea",
    "char",
    "cid",
    "cidr",
    "circle",
    "cstring",
    "date",
    "datemultirange",
    "daterange",
    "event_trigger",
    "fdw_handler",
    "float4",
    "float8",
    "index_am_handler",
    "inet",
    "int2",
    "int2vector",
    "int4",
    "int4multirange",
    "int4range",
    "int8",
    "int8multirange",
    "int8range",
    "internal",
    "interval",
    "json",
    "jsonb",
    "jsonpath",
    "language_handler",
    "line",
    "lseg",
    "macaddr",
    "macaddr8",
    "money",
    "name",
    "nummultirange",
    "numeric",
    "numrange",
    "oid",
    "oidvector",
    "path",
    "pg_lsn",
    "pg_snapshot",
    "point",
    "polygon",
    "record",
    "refcursor",
    "regclass",
    "regcollation",
    "regconfig",
    "regdictionary",
    "regnamespace",
    "regoper",
    "regoperator",
    "regproc",
    "regprocedure",
    "regrole",
    "regtype",
    "serial",
    "serial2",
    "serial4",
    "serial8",
    "smallserial",
    "table_am_handler",
    "text",
    "tid",
    "time",
    "timestamp",
    "timestamptz",
    "timetz",
    "trigger",
    "tsm_handler",
    "tsmultirange",
    "tsquery",
    "tsrange",
    "tstzmultirange",
    "tstzrange",
    "tsvector",
    "txid_snapshot",
    "unknown",
    "uuid",
    "varbit",
    "varchar",
    "void",
    "xid",
    "xid8",
    "xml",
})

#: Functions whose first argument names a sequence.
_SEQUENCE_FUNCTIONS: Final[frozenset[str]] = frozenset({"nextval", "currval", "setval"})


class _Collector:
    """Collect the references of one statement, without duplicates and without the objects that it creates."""

    def __init__(self, created: tuple[set[ObjectRef], set[ObjectRef], set[ObjectRef]]) -> None:
        self._created_relations, self._created_functions, self._created_types = created
        self.relations: list[ObjectRef] = []
        self.functions: list[ObjectRef] = []
        self.types: list[ObjectRef] = []
        self.notes: list[str] = []
        self._cte_names: set[str] = set()

    def collect(self, stmt: Message) -> None:
        """Add the references in ``stmt`` and in the SQL bodies of the functions that it creates."""
        nodes = [node for _, node in walk(stmt)]
        self._cte_names |= {node.ctename for node in nodes if isinstance(node, CommonTableExpr)}
        for node in nodes:
            if isinstance(node, RangeVar):
                self._add_relation(node)
            elif isinstance(node, FuncCall):
                self._add_function(node.funcname)
                self._add_sequence(node)
            elif isinstance(node, TypeName):
                self._add_type(node)
            elif isinstance(node, CreateTrigStmt):
                self._add_function(node.funcname)
            elif isinstance(node, CreateFunctionStmt):
                self._read_function_body(node)

    def _add_relation(self, node: RangeVar) -> None:
        if not node.schemaname and node.relname in self._cte_names:
            return
        _append(self.relations, ObjectRef(node.schemaname or None, node.relname), self._created_relations)

    def _add_function(self, names: Iterable[Node]) -> None:
        ref = _ref_from_names(names)
        if ref is not None and ref.schema != "pg_catalog":
            _append(self.functions, ref, self._created_functions)

    def _add_sequence(self, node: FuncCall) -> None:
        ref = _ref_from_names(node.funcname)
        if ref is None or ref.name not in _SEQUENCE_FUNCTIONS or ref.schema not in {None, "pg_catalog"}:
            return
        if not node.args:
            return
        arg = node.args[0]
        if arg.HasField("type_cast"):
            arg = arg.type_cast.arg
        if not arg.HasField("a_const") or not arg.a_const.HasField("sval"):
            return
        sequence = _parse_qualified_name(arg.a_const.sval.sval)
        if sequence is not None:
            _append(self.relations, sequence, self._created_relations)

    def _add_type(self, node: TypeName) -> None:
        ref = _ref_from_names(node.names)
        if ref is None:
            return
        if node.pct_type:
            names = [name.string.sval for name in node.names]
            if len(names) >= 2:
                table = ObjectRef(names[-3] if len(names) >= 3 else None, names[-2])
                _append(self.relations, table, self._created_relations)
            return
        if ref.schema == "pg_catalog" or (ref.schema is None and ref.name in _BUILTIN_TYPES):
            return
        _append(self.types, ref, self._created_types)

    def _read_function_body(self, stmt: CreateFunctionStmt) -> None:
        if stmt.HasField("sql_body"):
            return
        language = ""
        body: str | None = None
        for option in stmt.options:
            if not option.HasField("def_elem"):
                continue
            elem = option.def_elem
            if elem.defname == "language" and elem.arg.HasField("string"):
                language = elem.arg.string.sval.lower()
            elif elem.defname == "as" and elem.arg.HasField("list") and len(elem.arg.list.items) == 1:
                body = elem.arg.list.items[0].string.sval
        if body is None:
            return
        if language != "sql":
            self.notes.append(f"The function body is in language {language or 'unknown'}. postgast does not read it.")
            return
        try:
            body_tree = parse(body)
        except PgQueryError:
            self.notes.append("postgast cannot parse the SQL function body.")
            return
        for raw in body_tree.stmts:
            self.collect(raw.stmt)


def _created_objects(stmt: Node) -> tuple[set[ObjectRef], set[ObjectRef], set[ObjectRef]]:
    """Return the relations, functions, and types that a statement creates."""
    relations: set[ObjectRef] = set()
    functions: set[ObjectRef] = set()
    types: set[ObjectRef] = set()
    kind = stmt.WhichOneof("node")
    if kind is None:
        return relations, functions, types
    inner = getattr(stmt, kind)
    if isinstance(inner, CreateStmt):
        relations.add(_range_var_ref(inner.relation))
    elif isinstance(inner, ViewStmt):
        relations.add(_range_var_ref(inner.view))
    elif isinstance(inner, CreateSeqStmt):
        relations.add(_range_var_ref(inner.sequence))
    elif isinstance(inner, CreateTableAsStmt):
        relations.add(_range_var_ref(inner.into.rel))
    elif isinstance(inner, CompositeTypeStmt):
        # The parser stores the name of a composite type in a RangeVar.
        relations.add(_range_var_ref(inner.typevar))
        types.add(_range_var_ref(inner.typevar))
    elif isinstance(inner, CreateFunctionStmt):
        ref = _ref_from_names(inner.funcname)
        if ref is not None:
            functions.add(ref)
    elif kind in {"create_enum_stmt", "create_range_stmt"}:
        ref = _ref_from_names(inner.type_name)
        if ref is not None:
            types.add(ref)
    elif kind == "create_domain_stmt":
        ref = _ref_from_names(inner.domainname)
        if ref is not None:
            types.add(ref)
    if isinstance(inner, CreateStmt):
        # A table also creates a composite type with its own name.
        types.update(relations)
    return relations, functions, types


def _range_var_ref(node: RangeVar) -> ObjectRef:
    return ObjectRef(node.schemaname or None, node.relname)


def _ref_from_names(names: Iterable[Node]) -> ObjectRef | None:
    """Return the reference for a list of ``String`` nodes, such as ``FuncCall.funcname``."""
    parts = [name.string.sval for name in names if name.HasField("string")]
    if not parts:
        return None
    return ObjectRef(parts[-2] if len(parts) >= 2 else None, parts[-1])


def _parse_qualified_name(text: str) -> ObjectRef | None:
    """Parse a possibly qualified and quoted name, such as ``'public."Seq"'``, from a string literal."""
    parts: list[str] = []
    current: list[str] = []
    quoted = False
    index = 0
    while index < len(text):
        char = text[index]
        if quoted:
            if char == '"' and text[index + 1 : index + 2] == '"':
                current.append('"')
                index += 1
            elif char == '"':
                quoted = False
            else:
                current.append(char)
        elif char == '"':
            quoted = True
        elif char == ".":
            parts.append("".join(current))
            current = []
        else:
            current.append(char.lower())
        index += 1
    parts.append("".join(current))
    if not all(parts) or quoted:
        return None
    return ObjectRef(parts[-2] if len(parts) >= 2 else None, parts[-1])


def _append(items: list[ObjectRef], ref: ObjectRef, created: AbstractSet[ObjectRef]) -> None:
    if ref in created or ref in items:
        return
    items.append(ref)
