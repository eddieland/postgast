"""Compare a parse tree with the parse tree of the formatted SQL text."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from google.protobuf.descriptor import FieldDescriptor
from google.protobuf.message import Message

import postgast.pg_query_pb2 as pb

if TYPE_CHECKING:
    from google.protobuf.internal.containers import RepeatedCompositeFieldContainer

#: Byte offset fields whose names do not end in ``location``.
_OTHER_POSITION_FIELDS: Final = frozenset({"stmt_len", "list_start", "list_end", "rexpr_list_start", "rexpr_list_end"})

#: Schema name that :func:`~postgast.format_sql` removes from function and type names.
_PG_CATALOG: Final = "pg_catalog"


def same_tree(expected: pb.ParseResult, actual: pb.ParseResult) -> bool:
    """Return whether two parse trees describe the same statements.

    The comparison ignores differences that :func:`~postgast.format_sql` makes by design:

    - Byte offsets: every field whose name ends in ``location``, ``stmt_len``, and the start and end fields of lists.
    - A ``pg_catalog`` schema on a function name or a type name.
    - The ``funcformat`` of a ``FuncCall``. The formatter writes ``trim(x)`` as ``btrim(x)``, for example.
    - ``x IN (SELECT ...)`` and ``x = ANY (SELECT ...)``. PostgreSQL defines them as equal.

    Args:
        expected: The parse tree of the input.
        actual: The parse tree of the formatted text.

    Returns:
        ``True`` when the trees are equal after the changes above.
    """
    return _canonical(expected) == _canonical(actual)


def _canonical(tree: pb.ParseResult) -> bytes:
    copy = pb.ParseResult()
    copy.CopyFrom(tree)
    _strip(copy)
    return copy.SerializeToString(deterministic=True)


def _strip(message: Message) -> None:
    if isinstance(message, pb.FuncCall):
        _drop_pg_catalog(message.funcname)
        message.ClearField("funcformat")
    elif isinstance(message, pb.TypeName):
        _drop_pg_catalog(message.names)
    elif isinstance(message, pb.SubLink) and message.sub_link_type == pb.ANY_SUBLINK and _is_equals(message.oper_name):
        message.ClearField("oper_name")
    for field, value in message.ListFields():
        if field.type == FieldDescriptor.TYPE_MESSAGE:
            # ListFields gives a message for a singular field and a container for a repeated field.
            # FieldDescriptor.label is not in protobuf 7, so the type of the value decides.
            if isinstance(value, Message):
                _strip(value)
            else:
                for item in value:
                    _strip(item)
        elif _is_position(field.name):
            message.ClearField(field.name)


def _is_position(name: str) -> bool:
    return name.endswith("location") or name in _OTHER_POSITION_FIELDS


def _drop_pg_catalog(names: RepeatedCompositeFieldContainer[pb.Node]) -> None:
    if len(names) > 1 and names[0].WhichOneof("node") == "string" and names[0].string.sval == _PG_CATALOG:
        del names[0]


def _is_equals(names: RepeatedCompositeFieldContainer[pb.Node]) -> bool:
    return len(names) == 1 and names[0].WhichOneof("node") == "string" and names[0].string.sval == "="
