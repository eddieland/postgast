"""Rewrite a protobuf parse tree in place with a visitor."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Final, NamedTuple, TypeVar, cast, overload

from google.protobuf.descriptor import FieldDescriptor
from google.protobuf.message import Message

import postgast.pg_query_pb2 as pb
from postgast.nodes.base import AstNode
from postgast.walk import unwrap_node

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from google.protobuf.internal.containers import RepeatedCompositeFieldContainer

_M = TypeVar("_M", bound=Message)


class Ancestor(NamedTuple):
    """One step on the path from the root of the tree to the node that a :class:`Transformer` visits.

    Attributes:
        node: The ancestor message. ``Node`` wrappers are not in the path, so this is a concrete message such as
            ``SelectStmt``.
        field: The name of the field of *node* that holds the next step of the path.
        position: The index in *field* when the field is repeated, else ``None``.
    """

    node: Message
    field: str
    position: int | None


class _Action(Enum):
    """A return value of a ``visit_`` method that tells the :class:`Transformer` what to do."""

    REMOVE = "remove"
    SKIP = "skip"


#: Name of each ``Node`` oneof field, by message type name. For example ``"RangeVar"`` gives ``"range_var"``.
_NODE_FIELD_BY_TYPE: Final = {
    field.message_type.name: field.name for field in pb.Node.DESCRIPTOR.oneofs_by_name["node"].fields
}


class Transformer:
    """Base class for visitors that change a parse tree in place.

    Subclass and add ``visit_<TypeName>`` methods, as for :class:`~postgast.Visitor`. The transformer calls the method
    for a node before it visits the children of the node. The return value of the method says what happens next:

    - ``None``: keep the node, and visit its children.
    - :attr:`SKIP`: keep the node, and do not visit its children.
    - :attr:`REMOVE`: remove the node. In a repeated field, such as a target list, the item goes away. In a single
      field, the field becomes empty. PostgreSQL requires some fields, and ``deparse()`` fails when one is empty.
    - A message: replace the node with a copy of the message. The transformer does not visit the new node. The
      message can be a concrete message such as ``RangeVar``, a ``Node`` wrapper, or a typed :class:`AstNode`.

    To change a node after its children, call :meth:`generic_visit` in the method and then return :attr:`SKIP`.

    The :attr:`ancestors` property and :meth:`find_ancestor` tell a method where the node is in the tree.

    Examples:
        Rename a table and remove a column from the target list:

        >>> from postgast import Transformer, deparse, parse
        >>> class Rewrite(Transformer):
        ...     def visit_RangeVar(self, node):
        ...         if node.relname == "users":
        ...             node.relname = "accounts"
        ...
        ...     def visit_ResTarget(self, node):
        ...         if node.val.column_ref.fields[-1].string.sval == "password":
        ...             return self.REMOVE
        >>> tree = Rewrite().transform(parse("SELECT id, password FROM users"))
        >>> deparse(tree)
        'SELECT id FROM accounts'
    """

    #: Return value that removes the node from the tree.
    REMOVE: Final = _Action.REMOVE

    #: Return value that keeps the node and does not visit its children.
    SKIP: Final = _Action.SKIP

    def __init__(self) -> None:
        """Create a transformer. A subclass that does not call this method still works."""
        self._path: list[Ancestor] = []

    @overload
    def transform(self, node: _M) -> _M: ...

    @overload
    def transform(self, node: AstNode) -> Message: ...

    def transform(self, node: Message | AstNode) -> Message:
        """Visit *node* and its descendants, and change them in place.

        Args:
            node: The root of the tree, usually a ``ParseResult``. A typed :class:`AstNode` is also accepted.

        Returns:
            The root after the changes. This is the same protobuf message as *node*, or the replacement when the
            ``visit_`` method of the root returns a message.

        Raises:
            ValueError: If the ``visit_`` method of the root returns :attr:`REMOVE`.
            TypeError: If the ``visit_`` method of the root returns a message of another type.
        """
        self._path = []
        root = unwrap_node(node._pb if isinstance(node, AstNode) else node)  # pyright: ignore[reportPrivateUsage]
        result = self._visit(root)
        if result is self.REMOVE:
            msg = "the root of the tree cannot be removed"
            raise ValueError(msg)
        if isinstance(result, Message):
            if type(result) is not type(root):
                msg = f"the root is a {type(root).DESCRIPTOR.name}, so its replacement cannot be a {type(result).DESCRIPTOR.name}"
                raise TypeError(msg)
            return result
        return root

    @property
    def ancestors(self) -> Sequence[Ancestor]:
        """The path from the root to the parent of the node that the transformer visits now.

        The first item holds the root and the last item holds the parent. The tuple is empty for the root.
        """
        return tuple(getattr(self, "_path", ()))

    def find_ancestor(self, message_type: type[_M]) -> _M | None:
        """Return the nearest ancestor of the current node that has the type *message_type*.

        Args:
            message_type: A message class from ``postgast.pg_query_pb2``, such as ``SelectStmt``.

        Returns:
            The nearest ancestor of that type, or ``None`` when the path has none.
        """
        for ancestor in reversed(self.ancestors):
            if isinstance(ancestor.node, message_type):
                return ancestor.node
        return None

    def generic_visit(self, node: Message) -> None:
        """Visit the children of *node* and apply the changes that their ``visit_`` methods return.

        Args:
            node: A concrete protobuf message.
        """
        if not hasattr(self, "_path"):
            self._path = []  # A subclass __init__ can skip Transformer.__init__.
        for field, value in node.ListFields():
            if field.type != FieldDescriptor.TYPE_MESSAGE:
                continue
            if isinstance(value, Message):
                self._visit_single(node, field.name, value)
            else:
                self._visit_repeated(node, field.name, cast("RepeatedCompositeFieldContainer[Message]", value))

    def _visit(self, node: Message) -> Message | _Action | None:
        handler: Callable[[Message], Message | AstNode | _Action | None] = getattr(
            self, f"visit_{type(node).DESCRIPTOR.name}", self._default_visit
        )
        result = handler(node)
        if isinstance(result, AstNode):
            return result._pb  # pyright: ignore[reportPrivateUsage]
        if result is None:
            self.generic_visit(node)
        return result

    def _default_visit(self, node: Message) -> None:
        del node

    def _visit_single(self, parent: Message, field: str, slot: Message) -> None:
        self._path.append(Ancestor(parent, field, None))
        try:
            result = self._visit(unwrap_node(slot))
        finally:
            self._path.pop()
        if result is self.REMOVE:
            parent.ClearField(field)
        elif isinstance(result, Message):
            _replace(slot, result)

    def _visit_repeated(self, parent: Message, field: str, items: RepeatedCompositeFieldContainer[Message]) -> None:
        index = 0
        while index < len(items):
            slot = items[index]
            self._path.append(Ancestor(parent, field, index))
            try:
                result = self._visit(unwrap_node(slot))
            finally:
                self._path.pop()
            if result is self.REMOVE:
                del items[index]
                continue
            if isinstance(result, Message):
                _replace(slot, result)
            index += 1


def _replace(slot: Message, replacement: Message) -> None:
    """Write a copy of *replacement* into *slot*, the stored message in the parent field.

    Args:
        slot: A ``Node`` wrapper or a concrete message that a parent field holds.
        replacement: The new message.

    Raises:
        TypeError: If the field cannot hold the type of *replacement*.
    """
    copy = type(replacement)()
    copy.CopyFrom(replacement)  # The replacement can be a descendant of the slot, so copy it first.
    if isinstance(slot, pb.Node):
        if isinstance(copy, pb.Node):
            slot.CopyFrom(copy)
            return
        name = _NODE_FIELD_BY_TYPE.get(type(copy).DESCRIPTOR.name)
        if name is None:
            msg = f"a Node field cannot hold a {type(copy).DESCRIPTOR.name}"
            raise TypeError(msg)
        cast("Message", getattr(slot, name)).CopyFrom(copy)
        return
    concrete = unwrap_node(copy)
    if type(concrete) is not type(slot):
        msg = f"the field holds a {type(slot).DESCRIPTOR.name}, not a {type(concrete).DESCRIPTOR.name}"
        raise TypeError(msg)
    slot.CopyFrom(concrete)
