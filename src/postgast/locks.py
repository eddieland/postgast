"""Lock levels, table rewrites, and table scans for DDL statements.

``statement_locks`` reads a parse tree and returns, for each statement, the relations that the statement locks. Each
relation has the lock mode that PostgreSQL takes, and tells whether the statement rewrites the relation or scans it
while it holds the lock.

The rules follow ``AlterTableGetLockLevel()`` in PostgreSQL's ``src/backend/commands/tablecmds.c`` and the
`Explicit Locking <https://www.postgresql.org/docs/current/explicit-locking.html>`_ chapter of the documentation. When
the answer depends on facts that the SQL text does not hold (the old type of a column, the volatility of a user
function, whether a type is a domain), the rewrite or scan value is ``None`` and a note says why. When the lock level is
unclear, the helper reports the stronger lock and adds a note. It never reports a weaker lock than PostgreSQL takes.
"""

from __future__ import annotations

import enum
import typing
from typing import TYPE_CHECKING, Final

from postgast.pg_query_pb2 import (
    CONSTR_CHECK,
    CONSTR_DEFAULT,
    CONSTR_EXCLUSION,
    CONSTR_FOREIGN,
    CONSTR_GENERATED,
    CONSTR_IDENTITY,
    CONSTR_NOTNULL,
    CONSTR_PRIMARY,
    CONSTR_UNIQUE,
    DROP_CASCADE,
    OBJECT_COLUMN,
    OBJECT_FOREIGN_TABLE,
    OBJECT_INDEX,
    OBJECT_MATVIEW,
    OBJECT_POLICY,
    OBJECT_RULE,
    OBJECT_SEQUENCE,
    OBJECT_TABCONSTRAINT,
    OBJECT_TABLE,
    OBJECT_TRIGGER,
    OBJECT_VIEW,
    REINDEX_OBJECT_INDEX,
    REINDEX_OBJECT_TABLE,
    AlterTableType,
    Constraint,
    FuncCall,
    RangeVar,
)
from postgast.walk import walk

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from google.protobuf.internal.containers import RepeatedCompositeFieldContainer

    from postgast.pg_query_pb2 import (
        AlterObjectSchemaStmt,
        AlterPolicyStmt,
        AlterSeqStmt,
        AlterTableCmd,
        AlterTableStmt,
        ClusterStmt,
        ColumnDef,
        CommentStmt,
        CreatePolicyStmt,
        CreateStatsStmt,
        CreateStmt,
        CreateTrigStmt,
        DropStmt,
        IndexStmt,
        LockStmt,
        Node,
        ParseResult,
        RefreshMatViewStmt,
        ReindexStmt,
        RenameStmt,
        TruncateStmt,
        TypeName,
        VacuumStmt,
        ViewStmt,
    )


class LockMode(enum.IntEnum):
    """A PostgreSQL table lock mode.

    The values follow the order of PostgreSQL's ``lockdefs.h``, so a larger value is a stronger lock. ``label`` gives
    the name that PostgreSQL uses in ``LOCK TABLE`` (for example ``"ACCESS EXCLUSIVE"``).
    """

    ACCESS_SHARE = 1
    ROW_SHARE = 2
    ROW_EXCLUSIVE = 3
    SHARE_UPDATE_EXCLUSIVE = 4
    SHARE = 5
    SHARE_ROW_EXCLUSIVE = 6
    EXCLUSIVE = 7
    ACCESS_EXCLUSIVE = 8

    @property
    def blocks_reads(self) -> bool:
        """``True`` if the lock blocks ``SELECT`` on the relation (only ``ACCESS EXCLUSIVE`` does)."""
        return self is LockMode.ACCESS_EXCLUSIVE

    @property
    def blocks_writes(self) -> bool:
        """``True`` if the lock blocks ``INSERT``, ``UPDATE``, and ``DELETE`` on the relation."""
        return self >= LockMode.SHARE

    @property
    def label(self) -> str:
        """The lock mode name as PostgreSQL writes it in ``LOCK TABLE``, for example ``"ACCESS EXCLUSIVE"``."""
        return self.name.replace("_", " ")


class RelationLock(typing.NamedTuple):
    """A lock that a statement takes on one relation.

    Attributes:
        schema: Schema name, or ``None`` when the statement does not qualify the relation.
        name: Relation name (a table, index, view, materialized view, or sequence).
        mode: The lock mode that PostgreSQL takes.
        rewrite: ``True`` if the statement writes a new copy of the relation, ``False`` if it does not, and ``None``
            if the answer depends on facts outside the SQL text. ``notes`` then tells why.
        scan: ``True`` if the statement reads every row of the relation while it holds the lock (to build an index or
            to check a constraint), ``False`` if it does not, and ``None`` if the answer depends on facts outside the
            SQL text. A rewrite always counts as a scan.
        notes: Explanations for ``None`` values and for locks that PostgreSQL also takes on relations that the SQL
            text does not name.
    """

    schema: str | None
    name: str
    mode: LockMode
    rewrite: bool | None
    scan: bool | None
    notes: tuple[str, ...]


class StatementLocks(typing.NamedTuple):
    """The locks that one statement takes.

    Attributes:
        node_name: The protobuf oneof field name of the statement (for example ``"alter_table_stmt"``).
        relations: The locks on existing relations, one entry for each relation, in the order the statement names
            them.
        known: ``True`` if postgast has rules for this statement type. When ``False``, ``relations`` is empty and
            means "unknown", not "no locks".
        notes: Explanations that apply to the whole statement.
    """

    node_name: str
    relations: tuple[RelationLock, ...]
    known: bool
    notes: tuple[str, ...]

    @property
    def strongest(self) -> LockMode | None:
        """Return the strongest lock mode in ``relations``, or ``None`` when the statement locks no relation."""
        return max((lock.mode for lock in self.relations), default=None)


def statement_locks(tree: ParseResult) -> list[StatementLocks]:
    """Return the locks, rewrites, and scans of each statement in a parse tree.

    The result has one entry for each statement, in order. Each entry lists the existing relations that the statement
    locks, with the lock mode and whether the statement rewrites or scans the relation.

    The rules cover ``ALTER TABLE`` (all subcommands, also through ``ALTER INDEX``, ``ALTER VIEW``, ``ALTER MATERIALIZED
    VIEW``, and ``ALTER SEQUENCE``), ``CREATE INDEX``, ``DROP`` of tables, views, indexes, sequences, triggers,
    policies, and rules, ``REINDEX``, ``CREATE TRIGGER``, ``CREATE POLICY``, ``ALTER POLICY``, ``CREATE TABLE`` (foreign
    keys, ``PARTITION OF``, and ``INHERITS``), ``CREATE OR REPLACE VIEW``, ``CREATE STATISTICS``, ``COMMENT ON``,
    ``RENAME``, ``SET SCHEMA``, ``TRUNCATE``, ``VACUUM``, ``ANALYZE``, ``CLUSTER``, ``REFRESH MATERIALIZED VIEW``, and
    ``LOCK``. Statements that create objects without touching existing relations, such as ``CREATE FUNCTION``, have
    ``known=True`` and no relations. Other statements, including DML, have ``known=False``.

    Limits:

    - The helper does not list child tables of an inheritance tree or partitions of a partitioned table. PostgreSQL
      takes the same lock on them unless the statement uses ``ONLY``.
    - The helper does not list ``ACCESS SHARE`` locks that a statement takes to read other relations, for example the
      tables that a new view selects from.
    - A relation without a schema in the SQL text has ``schema=None``. The helper does not resolve the search path.

    Args:
        tree: A ``ParseResult`` from :func:`~postgast.parse`.

    Returns:
        One :class:`StatementLocks` for each statement in *tree*.

    Example:
        >>> from postgast import parse, statement_locks
        >>> [result] = statement_locks(parse("ALTER TABLE public.users ADD COLUMN age int"))
        >>> [(lock.name, lock.mode.label, lock.rewrite) for lock in result.relations]
        [('users', 'ACCESS EXCLUSIVE', False)]
    """
    return [_statement_locks(raw.stmt) for raw in tree.stmts]


#: Storage parameters that ``ALTER TABLE ... SET`` changes with ``SHARE UPDATE EXCLUSIVE``. Other parameters take
#: ``ACCESS EXCLUSIVE``. Source: the ``ALTER TABLE`` documentation and ``reloptions.c``.
_SHARE_UPDATE_RELOPTIONS: Final[frozenset[str]] = frozenset({
    "fillfactor",
    "toast_tuple_target",
    "parallel_workers",
    "log_autovacuum_min_duration",
    "vacuum_index_cleanup",
    "vacuum_truncate",
    "vacuum_max_eager_freeze_failure_rate",
})

#: Functions that are volatile in PostgreSQL. A column default that calls one of them makes ``ADD COLUMN`` rewrite the
#: table.
_VOLATILE_FUNCTIONS: Final[frozenset[str]] = frozenset({
    "clock_timestamp",
    "gen_random_uuid",
    "nextval",
    "random",
    "random_normal",
    "setseed",
    "timeofday",
    "uuid_generate_v1",
    "uuid_generate_v1mc",
    "uuid_generate_v4",
    "uuidv4",
    "uuidv7",
})

#: Common built-in functions that are not volatile. A default that calls only these functions does not make ``ADD
#: COLUMN`` rewrite the table.
_NON_VOLATILE_FUNCTIONS: Final[frozenset[str]] = frozenset({
    "array_length",
    "btrim",
    "concat",
    "concat_ws",
    "current_setting",
    "date_trunc",
    "json_build_array",
    "json_build_object",
    "jsonb_build_array",
    "jsonb_build_object",
    "length",
    "lower",
    "ltrim",
    "make_date",
    "make_interval",
    "make_timestamp",
    "make_timestamptz",
    "now",
    "rtrim",
    "statement_timestamp",
    "timezone",
    "to_date",
    "to_timestamp",
    "transaction_timestamp",
    "upper",
})

#: Type names that PostgreSQL defines with a ``nextval()`` default.
_SERIAL_TYPES: Final[frozenset[str]] = frozenset({
    "bigserial",
    "serial",
    "serial2",
    "serial4",
    "serial8",
    "smallserial",
})

#: Built-in type names that the parser does not qualify with ``pg_catalog``. A type outside this set and outside
#: ``pg_catalog`` can be a domain.
_BUILTIN_TYPES: Final[frozenset[str]] = frozenset({
    "bit",
    "bool",
    "box",
    "bpchar",
    "bytea",
    "char",
    "cidr",
    "circle",
    "date",
    "datemultirange",
    "daterange",
    "float4",
    "float8",
    "inet",
    "int2",
    "int4",
    "int4multirange",
    "int4range",
    "int8",
    "int8multirange",
    "int8range",
    "interval",
    "json",
    "jsonb",
    "jsonpath",
    "line",
    "lseg",
    "macaddr",
    "macaddr8",
    "money",
    "name",
    "numeric",
    "nummultirange",
    "numrange",
    "oid",
    "path",
    "pg_lsn",
    "pg_snapshot",
    "point",
    "polygon",
    "regclass",
    "text",
    "time",
    "timestamp",
    "timestamptz",
    "timetz",
    "tsmultirange",
    "tsquery",
    "tsrange",
    "tstzmultirange",
    "tstzrange",
    "tsvector",
    "uuid",
    "varbit",
    "varchar",
    "xml",
})

_AT: Final = AlterTableType

#: ``ALTER TABLE`` subcommands that take ``SHARE UPDATE EXCLUSIVE``. Every subcommand not in this mapping or in
#: ``_SHARE_ROW_EXCLUSIVE_SUBCOMMANDS`` takes ``ACCESS EXCLUSIVE``, except the special cases in ``_alter_table_cmd``.
_SHARE_UPDATE_SUBCOMMANDS: Final[frozenset[int]] = frozenset({
    _AT.Value("AT_SetStatistics"),
    _AT.Value("AT_ClusterOn"),
    _AT.Value("AT_DropCluster"),
    _AT.Value("AT_SetOptions"),
    _AT.Value("AT_ResetOptions"),
    _AT.Value("AT_ValidateConstraint"),
    _AT.Value("AT_DetachPartitionFinalize"),
})

#: ``ALTER TABLE`` subcommands that take ``SHARE ROW EXCLUSIVE`` (trigger changes affect writes only).
_SHARE_ROW_EXCLUSIVE_SUBCOMMANDS: Final[frozenset[int]] = frozenset({
    _AT.Value("AT_EnableTrig"),
    _AT.Value("AT_EnableAlwaysTrig"),
    _AT.Value("AT_EnableReplicaTrig"),
    _AT.Value("AT_EnableTrigAll"),
    _AT.Value("AT_EnableTrigUser"),
    _AT.Value("AT_DisableTrig"),
    _AT.Value("AT_DisableTrigAll"),
    _AT.Value("AT_DisableTrigUser"),
})

#: ``ALTER TABLE`` subcommands that always write a new copy of the relation.
_REWRITE_SUBCOMMANDS: Final[frozenset[int]] = frozenset({
    _AT.Value("AT_SetLogged"),
    _AT.Value("AT_SetUnLogged"),
    _AT.Value("AT_SetAccessMethod"),
    _AT.Value("AT_SetTableSpace"),
})

#: Relation object types for ``DROP``, ``RENAME``, and ``SET SCHEMA``.
_RELATION_OBJECTS: Final[frozenset[int]] = frozenset({
    OBJECT_TABLE,
    OBJECT_VIEW,
    OBJECT_MATVIEW,
    OBJECT_SEQUENCE,
    OBJECT_FOREIGN_TABLE,
    OBJECT_INDEX,
})

#: Object types whose name ends with the name of a table (``DROP TRIGGER t ON tbl``, ``COMMENT ON POLICY p ON tbl``).
_ON_TABLE_OBJECTS: Final[frozenset[int]] = frozenset({OBJECT_TRIGGER, OBJECT_POLICY, OBJECT_RULE, OBJECT_TABCONSTRAINT})

#: Statements that create new objects and lock no existing relation.
_NO_RELATION_LOCK_STATEMENTS: Final[frozenset[str]] = frozenset({
    "alter_enum_stmt",
    "alter_function_stmt",
    "composite_type_stmt",
    "create_domain_stmt",
    "create_enum_stmt",
    "create_extension_stmt",
    "create_function_stmt",
    "create_range_stmt",
    "create_schema_stmt",
    "create_seq_stmt",
    "create_table_as_stmt",
    "define_stmt",
    "variable_set_stmt",
    "transaction_stmt",
})

_REWRITE_NOTE: Final = "The statement writes a new copy of the relation and its indexes."


class _Lock(typing.NamedTuple):
    rel: RangeVar | tuple[str | None, str]
    mode: LockMode
    rewrite: bool | None = False
    scan: bool | None = False
    notes: tuple[str, ...] = ()


def _statement_locks(node: Node) -> StatementLocks:
    which = node.WhichOneof("node")
    if which is None:
        return StatementLocks("", (), known=False, notes=())
    stmt = getattr(node, which)
    handler = _HANDLERS.get(which)
    if handler is not None:
        locks, notes = handler(stmt)
        return StatementLocks(which, _merge(locks), known=True, notes=tuple(notes))
    if which in _NO_RELATION_LOCK_STATEMENTS:
        return StatementLocks(which, (), known=True, notes=())
    return StatementLocks(which, (), known=False, notes=())


def _merge(locks: Iterable[_Lock]) -> tuple[RelationLock, ...]:
    merged: dict[tuple[str | None, str], RelationLock] = {}
    for lock in locks:
        key = (lock.rel.schemaname or None, lock.rel.relname) if isinstance(lock.rel, RangeVar) else lock.rel
        old = merged.get(key)
        scan = _either(lock.scan, lock.rewrite)
        if old is None:
            merged[key] = RelationLock(key[0], key[1], lock.mode, lock.rewrite, scan, lock.notes)
        else:
            notes = old.notes + tuple(note for note in lock.notes if note not in old.notes)
            merged[key] = RelationLock(
                key[0],
                key[1],
                max(old.mode, lock.mode),
                _either(old.rewrite, lock.rewrite),
                _either(old.scan, scan),
                notes,
            )
    return tuple(merged.values())


def _either(a: bool | None, b: bool | None) -> bool | None:
    """Combine two tri-state facts: ``True`` wins, then ``None`` (unknown), then ``False``."""
    if a is True or b is True:
        return True
    if a is None or b is None:
        return None
    return False


def _alter_table(stmt: AlterTableStmt) -> tuple[list[_Lock], list[str]]:
    locks: list[_Lock] = []
    for item in stmt.cmds:
        locks.extend(_alter_table_cmd(stmt, item.alter_table_cmd))
    return locks, []


def _alter_table_cmd(stmt: AlterTableStmt, cmd: AlterTableCmd) -> list[_Lock]:  # noqa: C901, PLR0911, PLR0912
    rel = stmt.relation
    subtype = cmd.subtype
    definition = getattr(cmd, "def")
    if subtype in _SHARE_UPDATE_SUBCOMMANDS:
        scan = subtype == _AT.Value("AT_ValidateConstraint")
        return [_Lock(rel, LockMode.SHARE_UPDATE_EXCLUSIVE, scan=scan)]
    if subtype in _SHARE_ROW_EXCLUSIVE_SUBCOMMANDS:
        return [_Lock(rel, LockMode.SHARE_ROW_EXCLUSIVE)]
    if subtype in _REWRITE_SUBCOMMANDS:
        return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, rewrite=True, notes=(_REWRITE_NOTE,))]
    if subtype in {_AT.Value("AT_SetRelOptions"), _AT.Value("AT_ResetRelOptions")}:
        names = [item.def_elem.defname for item in definition.list.items]
        mode = (
            LockMode.SHARE_UPDATE_EXCLUSIVE
            if names and all(_is_share_update_reloption(name) for name in names)
            else LockMode.ACCESS_EXCLUSIVE
        )
        return [_Lock(rel, mode)]
    if subtype == _AT.Value("AT_AddColumn"):
        return _add_column(rel, definition.column_def)
    if subtype == _AT.Value("AT_AddConstraint"):
        return _add_constraint(rel, definition.constraint)
    if subtype == _AT.Value("AT_SetNotNull"):
        note = (
            f"PostgreSQL scans {_describe(rel)} to check for nulls unless a valid CHECK ({cmd.name} IS NOT NULL) "
            "constraint already proves it."
        )
        return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, scan=None, notes=(note,))]
    if subtype == _AT.Value("AT_AlterColumnType"):
        note = (
            f"PostgreSQL rewrites {_describe(rel)} and rebuilds its indexes on column {cmd.name} unless the old type "
            "converts to the new type without a change, for example varchar(20) to varchar(50) or to text. "
            "The SQL text does not hold the old type."
        )
        return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, rewrite=None, scan=None, notes=(note,))]
    if subtype == _AT.Value("AT_SetExpression"):
        note = (
            f"PostgreSQL rewrites {_describe(rel)} when column {cmd.name} is a stored generated column, and does not "
            "when it is a virtual generated column."
        )
        return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, rewrite=None, scan=None, notes=(note,))]
    if subtype == _AT.Value("AT_AlterConstraint"):
        alter = definition.a_t_alter_constraint
        if alter.alter_enforceability and alter.is_enforced:
            note = "PostgreSQL checks the existing rows when a constraint becomes ENFORCED."
            return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, scan=None, notes=(note,))]
        return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE)]
    if subtype == _AT.Value("AT_AttachPartition"):
        return _attach_partition(stmt, definition.partition_cmd.name)
    if subtype == _AT.Value("AT_DetachPartition"):
        mode = LockMode.SHARE_UPDATE_EXCLUSIVE if definition.partition_cmd.concurrent else LockMode.ACCESS_EXCLUSIVE
        return [_Lock(rel, mode), _Lock(definition.partition_cmd.name, mode)]
    if subtype in {_AT.Value("AT_AddInherit"), _AT.Value("AT_DropInherit")}:
        return [
            _Lock(rel, LockMode.ACCESS_EXCLUSIVE),
            _Lock(definition.range_var, LockMode.SHARE_UPDATE_EXCLUSIVE),
        ]
    return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE)]


def _is_share_update_reloption(name: str) -> bool:
    return name in _SHARE_UPDATE_RELOPTIONS or name.startswith("autovacuum_")


def _attach_partition(stmt: AlterTableStmt, partition: RangeVar) -> list[_Lock]:
    if stmt.objtype == OBJECT_INDEX:
        note = (
            "ALTER INDEX ... ATTACH PARTITION: postgast reports the strongest lock because the level is not documented."
        )
        return [
            _Lock(stmt.relation, LockMode.ACCESS_EXCLUSIVE, notes=(note,)),
            _Lock(partition, LockMode.ACCESS_EXCLUSIVE, notes=(note,)),
        ]
    parent_note = (
        f"If {_describe(stmt.relation)} has a default partition, PostgreSQL also takes an ACCESS EXCLUSIVE lock on it "
        "and scans it."
    )
    partition_note = (
        f"PostgreSQL scans {_describe(partition)} to check its rows against the partition bound unless a valid CHECK "
        "constraint already proves the bound."
    )
    return [
        _Lock(stmt.relation, LockMode.SHARE_UPDATE_EXCLUSIVE, notes=(parent_note,)),
        _Lock(partition, LockMode.ACCESS_EXCLUSIVE, scan=None, notes=(partition_note,)),
    ]


def _add_column(rel: RangeVar, column: ColumnDef) -> list[_Lock]:  # noqa: C901, PLR0912
    rewrite: bool | None = False
    scan: bool | None = False
    notes: list[str] = []
    extra: list[_Lock] = []
    default: Node | None = column.raw_default if column.HasField("raw_default") else None
    not_null = column.is_not_null

    type_name = _type_name(column.type_name)
    if type_name in _SERIAL_TYPES:
        rewrite = True
        notes.append(f"Type {type_name} adds a nextval() default, which is volatile.")
    elif not _is_builtin_type(column.type_name):
        rewrite = None
        notes.append(
            f"If {type_name} is a domain with constraints, PostgreSQL checks or rewrites every row of {_describe(rel)}."
        )

    for item in column.constraints:
        con = item.constraint
        if con.contype == CONSTR_DEFAULT:
            default = con.raw_expr
        elif con.contype == CONSTR_NOTNULL:
            not_null = True
        elif con.contype == CONSTR_IDENTITY:
            rewrite = True
            notes.append(f"An identity column fills a value in every row of {_describe(rel)}.")
        elif con.contype == CONSTR_GENERATED:
            if con.generated_kind == "s":
                rewrite = True
                notes.append(f"A stored generated column computes a value for every row of {_describe(rel)}.")
        elif con.contype == CONSTR_CHECK:
            if con.is_enforced and not con.skip_validation:
                scan = True
        elif con.contype in {CONSTR_PRIMARY, CONSTR_UNIQUE, CONSTR_EXCLUSION}:
            scan = True
        elif con.contype == CONSTR_FOREIGN:
            extra.append(_Lock(con.pktable, LockMode.SHARE_ROW_EXCLUSIVE))
            if con.is_enforced and not con.skip_validation:
                scan = True

    if default is not None:
        volatile, unknown = _default_volatility(default)
        if volatile:
            rewrite = True
            notes.append(f"The default calls {', '.join(volatile)}, which is volatile.")
        elif unknown and rewrite is not True:
            rewrite = None
            notes.append(
                f"PostgreSQL rewrites {_describe(rel)} if {', '.join(unknown)} is volatile. "
                "The SQL text does not show the volatility of a function."
            )
    elif not_null:
        scan = True

    return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, rewrite=rewrite, scan=scan, notes=tuple(notes)), *extra]


def _add_constraint(rel: RangeVar, con: Constraint) -> list[_Lock]:
    validates = not con.skip_validation
    if con.contype == CONSTR_FOREIGN:
        scan = validates and con.is_enforced
        return [
            _Lock(rel, LockMode.SHARE_ROW_EXCLUSIVE, scan=scan),
            _Lock(con.pktable, LockMode.SHARE_ROW_EXCLUSIVE),
        ]
    if con.contype in {CONSTR_PRIMARY, CONSTR_UNIQUE, CONSTR_EXCLUSION}:
        if con.indexname:
            if con.contype == CONSTR_PRIMARY:
                note = (
                    f"PostgreSQL scans {_describe(rel)} to check for nulls unless the key columns are already NOT NULL."
                )
                return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, scan=None, notes=(note,))]
            return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE)]
        return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, scan=True)]
    if con.contype == CONSTR_CHECK:
        return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, scan=validates and con.is_enforced)]
    if con.contype == CONSTR_NOTNULL:
        return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE, scan=validates)]
    return [_Lock(rel, LockMode.ACCESS_EXCLUSIVE)]


def _default_volatility(expr: Node) -> tuple[list[str], list[str]]:
    """Return the volatile and the unknown functions that a default expression calls."""
    volatile: list[str] = []
    unknown: list[str] = []
    for _field, node in walk(expr):
        if isinstance(node, FuncCall):
            name = node.funcname[-1].string.sval
            schema = node.funcname[0].string.sval if len(node.funcname) > 1 else None
            if name in _VOLATILE_FUNCTIONS and schema in {None, "pg_catalog", "public"}:
                volatile.append(f"{name}()")
            elif name not in _NON_VOLATILE_FUNCTIONS or schema not in {None, "pg_catalog"}:
                unknown.append(f"{schema}.{name}()" if schema else f"{name}()")
    return volatile, unknown


def _type_name(type_name: TypeName) -> str:
    names = [item.string.sval for item in type_name.names]
    return ".".join(names)


def _is_builtin_type(type_name: TypeName) -> bool:
    names = [item.string.sval for item in type_name.names]
    if len(names) > 1:
        return names[0] == "pg_catalog"
    return bool(names) and names[0] in _BUILTIN_TYPES


def _describe(rel: RangeVar | tuple[str | None, str]) -> str:
    schema, name = (rel.schemaname or None, rel.relname) if isinstance(rel, RangeVar) else rel
    return f"{schema}.{name}" if schema else name


def _qualified(names: Sequence[str]) -> tuple[str | None, str]:
    if len(names) >= 2:
        return names[-2], names[-1]
    return None, names[-1]


def _object_names(node: Node) -> list[str]:
    if node.HasField("list"):
        return [item.string.sval for item in node.list.items]
    if node.HasField("string"):
        return [node.string.sval]
    return []


def _create_index(stmt: IndexStmt) -> tuple[list[_Lock], list[str]]:
    mode = LockMode.SHARE_UPDATE_EXCLUSIVE if stmt.concurrent else LockMode.SHARE
    notes: tuple[str, ...] = ()
    if stmt.concurrent:
        notes = ("CREATE INDEX CONCURRENTLY scans the table twice and waits for older transactions.",)
    return [_Lock(stmt.relation, mode, scan=stmt.relation.inh, notes=notes)], []


def _drop(stmt: DropStmt) -> tuple[list[_Lock], list[str]]:
    locks: list[_Lock] = []
    notes: list[str] = []
    for obj in stmt.objects:
        names = _object_names(obj)
        if not names:
            continue
        if stmt.remove_type == OBJECT_INDEX:
            mode = LockMode.SHARE_UPDATE_EXCLUSIVE if stmt.concurrent else LockMode.ACCESS_EXCLUSIVE
            note = f"PostgreSQL also takes {_with_article(mode)} lock on the table of index {'.'.join(names)}."
            locks.append(_Lock(_qualified(names), mode, notes=(note,)))
        elif stmt.remove_type in _RELATION_OBJECTS:
            note = (
                f"If {'.'.join(names)} has foreign keys, PostgreSQL also takes an ACCESS EXCLUSIVE lock on the "
                "referenced tables."
            )
            table_notes = (note,) if stmt.remove_type == OBJECT_TABLE else ()
            locks.append(_Lock(_qualified(names), LockMode.ACCESS_EXCLUSIVE, notes=table_notes))
        elif stmt.remove_type in _ON_TABLE_OBJECTS:
            locks.append(_Lock(_qualified(names[:-1]), LockMode.ACCESS_EXCLUSIVE))
    if stmt.behavior == DROP_CASCADE:
        notes.append("CASCADE also drops dependent objects, which takes ACCESS EXCLUSIVE locks on their relations.")
    return locks, notes


def _rename(stmt: RenameStmt) -> tuple[list[_Lock], list[str]]:
    if stmt.rename_type == OBJECT_INDEX:
        return [_Lock(stmt.relation, LockMode.SHARE_UPDATE_EXCLUSIVE)], []
    if stmt.rename_type in _RELATION_OBJECTS or stmt.rename_type in {OBJECT_COLUMN, OBJECT_TABCONSTRAINT}:
        return [_Lock(stmt.relation, LockMode.ACCESS_EXCLUSIVE)], []
    if stmt.rename_type in {OBJECT_TRIGGER, OBJECT_POLICY, OBJECT_RULE}:
        return [_Lock(stmt.relation, LockMode.ACCESS_EXCLUSIVE)], []
    return [], []


def _set_schema(stmt: AlterObjectSchemaStmt) -> tuple[list[_Lock], list[str]]:
    if stmt.object_type in _RELATION_OBJECTS:
        return [_Lock(stmt.relation, LockMode.ACCESS_EXCLUSIVE)], []
    return [], []


def _create_table(stmt: CreateStmt) -> tuple[list[_Lock], list[str]]:
    locks: list[_Lock] = []
    if stmt.HasField("partbound"):
        note = "If the parent table has a default partition, PostgreSQL also locks it and scans it."
        locks.extend(_Lock(parent.range_var, LockMode.ACCESS_EXCLUSIVE, notes=(note,)) for parent in stmt.inh_relations)
    else:
        locks.extend(_Lock(parent.range_var, LockMode.SHARE_UPDATE_EXCLUSIVE) for parent in stmt.inh_relations)
    for _field, node in walk(stmt):
        if isinstance(node, Constraint) and node.contype == CONSTR_FOREIGN:
            locks.append(_Lock(node.pktable, LockMode.SHARE_ROW_EXCLUSIVE))
    return locks, []


def _relations(rels: RepeatedCompositeFieldContainer[Node], mode: LockMode, **kwargs: typing.Any) -> list[_Lock]:
    return [_Lock(item.range_var, mode, **kwargs) for item in rels]


def _create_trigger(stmt: CreateTrigStmt) -> tuple[list[_Lock], list[str]]:
    return [_Lock(stmt.relation, LockMode.SHARE_ROW_EXCLUSIVE)], []


def _policy(stmt: CreatePolicyStmt | AlterPolicyStmt) -> tuple[list[_Lock], list[str]]:
    return [_Lock(stmt.table, LockMode.ACCESS_EXCLUSIVE)], []


def _view(stmt: ViewStmt) -> tuple[list[_Lock], list[str]]:
    if not stmt.replace:
        return [], []
    note = "PostgreSQL takes this lock only when the view already exists."
    return [_Lock(stmt.view, LockMode.ACCESS_EXCLUSIVE, notes=(note,))], []


def _create_stats(stmt: CreateStatsStmt) -> tuple[list[_Lock], list[str]]:
    return _relations(stmt.relations, LockMode.SHARE_UPDATE_EXCLUSIVE), []


def _comment(stmt: CommentStmt) -> tuple[list[_Lock], list[str]]:
    names = _object_names(stmt.object)
    if not names:
        return [], []
    if stmt.objtype in _RELATION_OBJECTS:
        return [_Lock(_qualified(names), LockMode.SHARE_UPDATE_EXCLUSIVE)], []
    if stmt.objtype == OBJECT_COLUMN or stmt.objtype in _ON_TABLE_OBJECTS:
        return [_Lock(_qualified(names[:-1]), LockMode.SHARE_UPDATE_EXCLUSIVE)], []
    return [], []


def _truncate(stmt: TruncateStmt) -> tuple[list[_Lock], list[str]]:
    return _relations(stmt.relations, LockMode.ACCESS_EXCLUSIVE), []


def _vacuum(stmt: VacuumStmt) -> tuple[list[_Lock], list[str]]:
    options = {item.def_elem.defname for item in stmt.options}
    full = stmt.is_vacuumcmd and "full" in options
    mode = LockMode.ACCESS_EXCLUSIVE if full else LockMode.SHARE_UPDATE_EXCLUSIVE
    notes = (_REWRITE_NOTE,) if full else ()
    scan = stmt.is_vacuumcmd
    locks = [_Lock(item.vacuum_relation.relation, mode, rewrite=full, scan=scan, notes=notes) for item in stmt.rels]
    statement_notes = (
        [] if locks else [f"Without a table list, the statement takes {_with_article(mode)} lock on every table."]
    )
    return locks, statement_notes


def _cluster(stmt: ClusterStmt) -> tuple[list[_Lock], list[str]]:
    if not stmt.HasField("relation"):
        return [], ["Without a table, CLUSTER takes an ACCESS EXCLUSIVE lock on every table that has a cluster index."]
    return [_Lock(stmt.relation, LockMode.ACCESS_EXCLUSIVE, rewrite=True, notes=(_REWRITE_NOTE,))], []


def _refresh(stmt: RefreshMatViewStmt) -> tuple[list[_Lock], list[str]]:
    if stmt.concurrent:
        return [_Lock(stmt.relation, LockMode.EXCLUSIVE, scan=True)], []
    return [_Lock(stmt.relation, LockMode.ACCESS_EXCLUSIVE, rewrite=True, notes=(_REWRITE_NOTE,))], []


def _reindex(stmt: ReindexStmt) -> tuple[list[_Lock], list[str]]:
    concurrent = any(item.def_elem.defname == "concurrently" for item in stmt.params)
    if stmt.kind not in {REINDEX_OBJECT_TABLE, REINDEX_OBJECT_INDEX}:
        mode = LockMode.SHARE_UPDATE_EXCLUSIVE if concurrent else LockMode.ACCESS_EXCLUSIVE
        return [], [f"REINDEX of a schema or database takes {_with_article(mode)} lock on each index that it rebuilds."]
    if concurrent:
        return [_Lock(stmt.relation, LockMode.SHARE_UPDATE_EXCLUSIVE, scan=True)], []
    if stmt.kind == REINDEX_OBJECT_TABLE:
        note = "PostgreSQL also takes an ACCESS EXCLUSIVE lock on each index of the table, which blocks queries that use it."
        return [_Lock(stmt.relation, LockMode.SHARE, scan=True, notes=(note,))], []
    note = "PostgreSQL also takes a SHARE lock on the table of the index, which blocks writes."
    return [_Lock(stmt.relation, LockMode.ACCESS_EXCLUSIVE, scan=True, notes=(note,))], []


def _lock(stmt: LockStmt) -> tuple[list[_Lock], list[str]]:
    try:
        mode = LockMode(stmt.mode)
    except ValueError:
        mode = LockMode.ACCESS_EXCLUSIVE
    return _relations(stmt.relations, mode), []


def _alter_sequence(stmt: AlterSeqStmt) -> tuple[list[_Lock], list[str]]:
    return [_Lock(stmt.sequence, LockMode.SHARE_ROW_EXCLUSIVE)], []


_HANDLERS: Final[Mapping[str, Callable[[typing.Any], tuple[list[_Lock], list[str]]]]] = {
    "alter_object_schema_stmt": _set_schema,
    "alter_policy_stmt": _policy,
    "alter_seq_stmt": _alter_sequence,
    "alter_table_stmt": _alter_table,
    "cluster_stmt": _cluster,
    "comment_stmt": _comment,
    "create_policy_stmt": _policy,
    "create_stats_stmt": _create_stats,
    "create_stmt": _create_table,
    "create_trig_stmt": _create_trigger,
    "drop_stmt": _drop,
    "index_stmt": _create_index,
    "lock_stmt": _lock,
    "refresh_mat_view_stmt": _refresh,
    "reindex_stmt": _reindex,
    "rename_stmt": _rename,
    "truncate_stmt": _truncate,
    "vacuum_stmt": _vacuum,
    "view_stmt": _view,
}


def _with_article(mode: LockMode) -> str:
    """Return the label of ``mode`` with its English article, for example ``"an ACCESS EXCLUSIVE"``."""
    article = "an" if mode.label[0] in "AEIOU" else "a"
    return f"{article} {mode.label}"
