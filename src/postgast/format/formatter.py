"""Pretty-print SQL with the libpg_query pretty printer."""

from __future__ import annotations

import bisect
import warnings
from typing import TYPE_CHECKING, Final

import postgast.pg_query_pb2 as pb
from postgast.deparse import deparse
from postgast.errors import FormatCheckError
from postgast.format.check import same_tree
from postgast.parse import parse
from postgast.scan import scan

if TYPE_CHECKING:
    from collections.abc import Sequence

    from postgast.pg_query_pb2 import ParseResult

#: Scan token types that are comments. The statement terminator goes after the last token that is not a comment.
_COMMENT_TOKENS: Final = frozenset({pb.SQL_COMMENT, pb.C_COMMENT})

#: Byte table that changes every byte to a space, except the newline.
_BLANK: Final = bytes(byte if byte == ord("\n") else ord(" ") for byte in range(256))


def format_sql(
    sql: str | ParseResult,
    *,
    indent_size: int = 4,
    max_line_length: int = 80,
    commas_start_of_line: bool = False,
    check: bool = False,
    line_width: int | None = None,
) -> str:
    """Format a SQL string or ParseResult with the libpg_query pretty printer.

    ``format_sql`` calls :func:`~postgast.deparse` with ``pretty_print=True`` for each statement. When *sql* is a
    string, the comments in it appear in the output. A comment stays with the statement that it is in. A comment on
    the line where a statement ends stays with that statement.

    Args:
        sql: A SQL string or an already-parsed ``ParseResult``. A ``ParseResult`` has no comments.
        indent_size: The number of spaces for each indentation level.
        max_line_length: The line length at which a list of items wraps.
        commas_start_of_line: Put the separating comma at the start of each line in a list.
        check: When ``True``, parse the output and compare its tree with the input tree. The comparison ignores
            byte offsets. It also ignores the changes that the printer makes by design: it can remove the
            ``pg_catalog`` schema from function and type names, and it can write a function call in another form.
            Use this argument when you write the output to a file. The check parses the SQL a second time.
        line_width: Deprecated. Use *max_line_length*. A value here replaces *max_line_length* and gives a
            ``DeprecationWarning``.

    Returns:
        The formatted SQL. Each statement ends with a semicolon. A blank line separates two statements. The text has
        no trailing newline.

    Raises:
        PgQueryError: If *sql* is a string that cannot be parsed, or if *check* is ``True`` and the output cannot be
            parsed.
        FormatCheckError: If *check* is ``True`` and the output parses to another tree.

    Examples:
        >>> from postgast import format_sql
        >>> print(format_sql("select a, b from t where a > 1 -- recent rows", check=True))
        SELECT a, b
        FROM t
        WHERE a > 1;
        -- recent rows
    """
    if line_width is not None:
        warnings.warn("format_sql(line_width=...) is deprecated, use max_line_length", DeprecationWarning, stacklevel=2)
        max_line_length = line_width
    tree: ParseResult = parse(sql) if isinstance(sql, str) else sql
    source = b""
    comments: list[int] = []
    if isinstance(sql, str):
        source = sql.encode("utf-8")
        comments = sorted(token.start for token in scan(sql).tokens if token.token in _COMMENT_TOKENS)
    parts: list[str] = []
    for index, raw_stmt in enumerate(tree.stmts):
        single = pb.ParseResult(version=tree.version)
        single.stmts.add().CopyFrom(raw_stmt)
        text = deparse(
            single,
            pretty_print=True,
            comments_from=_comments_of(source, tree, index, comments) if comments else None,
            indent_size=indent_size,
            max_line_length=max_line_length,
            commas_start_of_line=commas_start_of_line,
        )
        parts.append(_terminate(text.strip()))
    output = "\n\n".join(parts)
    if check and not same_tree(tree, parse(output)):
        original = sql if isinstance(sql, str) else deparse(sql)
        raise FormatCheckError(original, output)
    return output


def _comments_of(source: bytes, tree: ParseResult, index: int, comments: Sequence[int]) -> str | None:
    """Return *source* with spaces in place of every byte outside statement *index*.

    The byte length stays the same, so the source locations in *tree* still point to the same text. The libpg_query
    printer then writes only the comments of that statement. The return value is ``None`` when no comment starts in
    the text of the statement. *comments* holds the byte offset of each comment in *source*, in order.
    """
    start = 0 if index == 0 else _boundary(source, tree.stmts[index - 1])
    end = len(source) if index == len(tree.stmts) - 1 else _boundary(source, tree.stmts[index])
    if bisect.bisect_left(comments, start) == bisect.bisect_left(comments, end):
        return None
    blank = source[:start].translate(_BLANK) + source[start:end] + source[end:].translate(_BLANK)
    return blank.decode("utf-8")


def _boundary(source: bytes, raw_stmt: pb.RawStmt) -> int:
    """Return the byte offset where the text of *raw_stmt* ends: after the first newline that follows the statement."""
    end = raw_stmt.stmt_location + raw_stmt.stmt_len if raw_stmt.stmt_len else len(source)
    newline = source.find(b"\n", end)
    return len(source) if newline == -1 else newline + 1


def _terminate(text: str) -> str:
    """Put a semicolon after the last token of *text* that is not a comment."""
    encoded = text.encode("utf-8")
    end = max((token.end for token in scan(text).tokens if token.token not in _COMMENT_TOKENS), default=len(encoded))
    return (encoded[:end] + b";" + encoded[end:]).decode("utf-8")
