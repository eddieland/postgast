"""SQL query deparsing via libpg_query."""

from __future__ import annotations

import ctypes
from typing import TYPE_CHECKING

from postgast.errors import check_error
from postgast.native import PgQueryProtobuf, PostgresDeparseOpts, lib
from postgast.nodes.base import AstNode

if TYPE_CHECKING:
    from google.protobuf.message import Message

    from postgast.pg_query_pb2 import ParseResult


def deparse(
    tree: ParseResult | AstNode,
    *,
    pretty_print: bool = False,
    comments_from: str | None = None,
    indent_size: int = 4,
    max_line_length: int = 80,
    trailing_newline: bool = False,
    commas_start_of_line: bool = False,
) -> str:
    """Convert a protobuf parse tree back into a SQL string.

    Calls libpg_query's ``pg_query_deparse_protobuf_opts`` to convert a ``ParseResult`` AST back into SQL text. This is
    the inverse of :func:`postgast.parse`.

    Note:
        The deparsed SQL is canonicalized by libpg_query and may differ from the original query in whitespace, casing,
        or parenthesization while remaining semantically equivalent.

    Args:
        tree: A ``ParseResult`` protobuf message (as returned by :func:`postgast.parse`), or a typed ``AstNode``
            wrapper.
        pretty_print: Write the SQL on several lines with indentation. The layout comes from libpg_query.
        comments_from: The SQL text that *tree* was parsed from. When set, the comments in that text appear in the
            output. The comments go back to their place by source location, so *tree* must come from this text.
        indent_size: The number of spaces for each indentation level. Applies only with *pretty_print*.
        max_line_length: The line length at which a list of items wraps. Applies only with *pretty_print*.
        trailing_newline: End the output with a newline. Applies only with *pretty_print*.
        commas_start_of_line: Put the separating comma at the start of each line in a list. Applies only with
            *pretty_print*.

    Returns:
        The deparsed SQL string.

    Raises:
        PgQueryError: If the parse tree cannot be deparsed, or if *comments_from* cannot be scanned.

    Example:
        >>> from postgast import parse, deparse
        >>> tree = parse("SELECT id FROM users")
        >>> deparse(tree)
        'SELECT id FROM users'
        >>> sql = "SELECT id /* primary key */ FROM users"
        >>> deparse(parse(sql), comments_from=sql)
        'SELECT id FROM users /* primary key */'
    """
    pb: Message = tree._pb if isinstance(tree, AstNode) else tree  # pyright: ignore[reportPrivateUsage]
    data = pb.SerializeToString()
    buf = ctypes.create_string_buffer(data)
    pbuf = PgQueryProtobuf(len=len(data), data=ctypes.cast(buf, ctypes.c_void_p).value)
    opts = PostgresDeparseOpts(
        pretty_print=pretty_print,
        indent_size=indent_size,
        max_line_length=max_line_length,
        trailing_newline=trailing_newline,
        commas_start_of_line=commas_start_of_line,
    )
    if comments_from is None:
        return _deparse_with_opts(pbuf, opts)

    comments = lib.pg_query_deparse_comments_for_query(comments_from.encode("utf-8"))
    try:
        check_error(comments)
        opts.comments = comments.comments
        opts.comment_count = comments.comment_count
        return _deparse_with_opts(pbuf, opts)
    finally:
        lib.pg_query_free_deparse_comments_result(comments)


def _deparse_with_opts(pbuf: PgQueryProtobuf, opts: PostgresDeparseOpts) -> str:
    result = lib.pg_query_deparse_protobuf_opts(pbuf, opts)
    try:
        check_error(result)
        query: bytes = result.query
        return query.decode("utf-8")
    finally:
        lib.pg_query_free_deparse_result(result)
