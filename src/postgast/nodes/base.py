"""Base class, registry, and helper functions for typed AST wrappers."""

# ruff: noqa: D105,D107

from __future__ import annotations

import functools
import keyword
from typing import TYPE_CHECKING, Any, Final

from google.protobuf.descriptor import FieldDescriptor
from google.protobuf.message import Message
from google.protobuf.message_factory import GetMessageClass

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from google.protobuf.descriptor import Descriptor


class AstNode:
    """Base class for all typed AST wrappers.

    A wrapper holds a protobuf message. Reading a field returns a wrapper or a Python value. Setting a field writes to
    the protobuf message.

    Construct a wrapper in one of two ways:

    - ``RangeVar(message)`` wraps an existing ``pg_query_pb2.RangeVar`` message. The wrapper shares the message.
    - ``RangeVar(relname="users", inh=True)`` creates a new message and sets each field from a keyword argument.

    Setting a field copies the value. Setting a node field to a wrapper copies the message of the wrapper into the tree.
    Later changes to that wrapper do not change the tree. Read the field again to get a wrapper on the copy. A list
    field takes a new list as a whole. The list that a list field returns is a new list, so ``append`` on it does not
    change the tree.
    """

    __slots__ = ("_pb",)

    def __init__(self, pb: Message | None = None, /, **fields: Any) -> None:
        if pb is None:
            pb = _message_class(type(self))()
        elif fields:
            msg = f"{type(self).__name__}() takes a message or keyword arguments, not both"
            raise TypeError(msg)
        self._pb = pb
        for name, value in fields.items():
            if not isinstance(getattr(type(self), name, None), property):
                msg = f"{type(self).__name__}() got an unexpected keyword argument {name!r}"
                raise TypeError(msg)
            setattr(self, name, value)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(...)"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, AstNode):
            return self._pb == other._pb
        return NotImplemented  # type: ignore[return-value]

    def __hash__(self) -> int:
        return id(self._pb)

    def to_dict(self) -> dict[str, Any]:
        """Convert the wrapper tree to plain ``dict`` and ``list`` values.

        Each node becomes a ``dict`` with the key ``"_type"`` for the node type, and a key for each field that is set.
        A field with the default value is left out. An enum field holds the name of the enum value.

        Returns:
            The tree as nested ``dict``, ``list``, ``str``, ``int``, ``float``, and ``bool`` values.

        Example:
            >>> from postgast.nodes import RangeVar
            >>> RangeVar(relname="users", inh=True).to_dict()
            {'_type': 'RangeVar', 'relname': 'users', 'inh': True}
        """
        return _message_to_dict(self._pb)


_REGISTRY: Final[dict[str, type[AstNode]]] = {}


def _wrap(pb: Message) -> AstNode:
    """Wrap a protobuf message in its typed AST wrapper."""
    desc = type(pb).DESCRIPTOR
    # Unwrap Node oneof if needed
    if len(desc.oneofs) == 1 and desc.oneofs[0].name == "node":
        which = pb.WhichOneof("node")
        if which is not None:
            pb = getattr(pb, which)
    cls = _REGISTRY.get(type(pb).DESCRIPTOR.name, AstNode)
    return cls(pb)


def _wrap_node_optional(pb: Message) -> AstNode | None:
    """Wrap a Node oneof field, returning None if unset."""
    which = pb.WhichOneof("node")
    if which is None:
        return None
    inner = getattr(pb, which)
    cls = _REGISTRY.get(type(inner).DESCRIPTOR.name, AstNode)
    return cls(inner)


def _wrap_list(repeated: Iterable[Message]) -> list[AstNode]:
    """Wrap a repeated Node field into a list of typed wrappers."""
    result: list[AstNode] = []
    for item in repeated:
        which = item.WhichOneof("node")
        if which is not None:
            inner = getattr(item, which)
            cls = _REGISTRY.get(type(inner).DESCRIPTOR.name, AstNode)
            result.append(cls(inner))
    return result


def _message_class(cls: type[AstNode]) -> type[Message]:
    """Return the protobuf message class that wrapper class *cls* holds."""
    import postgast.pg_query_pb2 as pg_query_pb2  # noqa: PLC0415

    for klass in cls.__mro__:
        if klass is AstNode:
            break
        found = getattr(pg_query_pb2, klass.__name__, None)
        if found is None:
            parent, _, child = klass.__name__.rpartition("_")
            found = getattr(getattr(pg_query_pb2, parent, None), child, None)
        if isinstance(found, type) and issubclass(found, Message):
            return found
    msg = f"{cls.__name__} has no protobuf message type, so it needs a message argument"
    raise TypeError(msg)


@functools.cache
def _node_fields() -> Mapping[str, str]:
    """Return the name of each ``Node`` oneof field, by message type name."""
    import postgast.pg_query_pb2 as pg_query_pb2  # noqa: PLC0415

    return {field.message_type.name: field.name for field in pg_query_pb2.Node.DESCRIPTOR.oneofs_by_name["node"].fields}


def _is_node(desc: Descriptor) -> bool:
    """Return whether *desc* is the ``Node`` oneof wrapper."""
    return len(desc.oneofs) == 1 and desc.oneofs[0].name == "node"


def _inner_message(value: object, field_name: str) -> Message:
    """Return the protobuf message of *value*, without a ``Node`` wrapper."""
    if isinstance(value, AstNode):
        value = value._pb  # noqa: SLF001
    if not isinstance(value, Message):
        msg = f"{field_name} takes a node, not {type(value).__name__}"
        raise TypeError(msg)
    if _is_node(value.DESCRIPTOR):
        which = value.WhichOneof("node")
        if which is None:
            msg = f"{field_name} takes a node, not an empty Node"
            raise TypeError(msg)
        value = getattr(value, which)
    return value


def _to_message(value: object, desc: Descriptor, field_name: str) -> Message:
    """Return a new message of type *desc* that holds a copy of *value*."""
    inner = _inner_message(value, field_name)
    if _is_node(desc):
        node_field = _node_fields().get(inner.DESCRIPTOR.name)
        if node_field is None:
            msg = f"{field_name} takes a node, and a {inner.DESCRIPTOR.name} cannot be a node"
            raise TypeError(msg)
        result = GetMessageClass(desc)()
        getattr(result, node_field).CopyFrom(inner)
        return result
    if inner.DESCRIPTOR.full_name != desc.full_name:
        msg = f"{field_name} takes {desc.name}, not {inner.DESCRIPTOR.name}"
        raise TypeError(msg)
    result = GetMessageClass(desc)()
    result.CopyFrom(inner)
    return result


def _set_field(pb: Message, name: str, value: Any) -> None:
    """Set field *name* of *pb* to *value*. A generated setter calls this function."""
    field = pb.DESCRIPTOR.fields_by_name[name]
    label = f"{pb.DESCRIPTOR.name}.{name}"
    if _is_repeated(field):
        if isinstance(value, (str, bytes, AstNode, Message)):
            msg = f"{label} takes a list, not {type(value).__name__}"
            raise TypeError(msg)
        items = list(value)
        container = getattr(pb, name)
        if field.type == FieldDescriptor.TYPE_MESSAGE:
            new = [_to_message(item, field.message_type, label) for item in items]
            del container[:]
            container.extend(new)
        else:
            del container[:]
            container.extend(items)
    elif field.type == FieldDescriptor.TYPE_MESSAGE:
        if value is None:
            pb.ClearField(name)
        else:
            getattr(pb, name).CopyFrom(_to_message(value, field.message_type, label))
    else:
        setattr(pb, name, value)


def _set_oneof(pb: Message, oneof_name: str, value: Any) -> None:
    """Set a oneof such as ``A_Const.val`` from a node. A generated setter calls this function."""
    oneof = pb.DESCRIPTOR.oneofs_by_name[oneof_name]
    if value is None:
        which = pb.WhichOneof(oneof_name)
        if which is not None:
            pb.ClearField(which)
        return
    inner = _inner_message(value, f"{pb.DESCRIPTOR.name}.{oneof_name}")
    for field in oneof.fields:
        if field.type == FieldDescriptor.TYPE_MESSAGE and field.message_type.full_name == inner.DESCRIPTOR.full_name:
            getattr(pb, field.name).CopyFrom(_to_message(inner, field.message_type, oneof_name))
            return
    names = ", ".join(f.message_type.name for f in oneof.fields if f.type == FieldDescriptor.TYPE_MESSAGE)
    msg = f"{pb.DESCRIPTOR.name}.{oneof_name} takes one of {names}, not {inner.DESCRIPTOR.name}"
    raise TypeError(msg)


def _message_to_dict(pb: Message) -> dict[str, Any]:
    """Convert *pb* to a ``dict``. ``Node`` wrappers are left out."""
    result: dict[str, Any] = {"_type": pb.DESCRIPTOR.name}
    for field, value in pb.ListFields():
        key = field.name + "_" if keyword.iskeyword(field.name) else field.name
        if _is_repeated(field):
            result[key] = [_value_to_plain(field, item) for item in value]
        else:
            result[key] = _value_to_plain(field, value)
    return result


def _is_repeated(field: FieldDescriptor) -> bool:
    """Tell whether *field* is a repeated field.

    protobuf 7 removes ``FieldDescriptor.label`` and protobuf 5 has no ``is_repeated``, so this function reads either.
    """
    is_repeated = getattr(field, "is_repeated", None)
    if is_repeated is not None:
        return bool(is_repeated)
    return field.label == FieldDescriptor.LABEL_REPEATED


def _value_to_plain(field: FieldDescriptor, value: Any) -> Any:
    """Convert one field value to a plain Python value."""
    if field.type == FieldDescriptor.TYPE_MESSAGE:
        if _is_node(value.DESCRIPTOR):
            which = value.WhichOneof("node")
            return None if which is None else _message_to_dict(getattr(value, which))
        return _message_to_dict(value)
    if field.type == FieldDescriptor.TYPE_ENUM:
        enum_value = field.enum_type.values_by_number.get(value)
        return value if enum_value is None else enum_value.name
    return value


def wrap(tree: Message) -> AstNode:
    """Wrap a protobuf message tree in typed AST wrappers.

    This is the main entry point. Pass a ``ParseResult`` from ``postgast.parse()`` to get a fully typed wrapper tree.

    Args:
        tree: Any protobuf ``Message`` (typically ``ParseResult``).

    Returns:
        A typed ``AstNode`` wrapper. Access fields as properties; nested nodes are wrapped lazily on access.

    Example:
        >>> from postgast import parse
        >>> from postgast.nodes import wrap, SelectStmt
        >>> tree = wrap(parse("SELECT 1"))
        >>> stmt = tree.stmts[0].stmt
        >>> isinstance(stmt, SelectStmt)
        True
    """
    if isinstance(tree, AstNode):
        return tree
    return _wrap(tree)
