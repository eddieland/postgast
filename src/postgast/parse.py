"""SQL query parsing via libpg_query."""

from __future__ import annotations

import ctypes

from postgast.errors import check_error
from postgast.native import lib
from postgast.options import ParseMode, parser_options
from postgast.pg_query_pb2 import ParseResult


def parse(
    query: str,
    *,
    mode: ParseMode | int = ParseMode.DEFAULT,
    standard_conforming_strings: bool = True,
    backslash_quote: bool = True,
    escape_string_warning: bool = True,
) -> ParseResult:
    r"""Parse a SQL query into a protobuf AST.

    Calls libpg_query's ``pg_query_parse_protobuf`` to parse the query and returns the deserialized ``ParseResult``
    protobuf message containing the abstract syntax tree. With a parser option that is not the default, the function
    calls ``pg_query_parse_protobuf_opts``.

    *mode* selects the kind of text to parse. ``ParseMode.PLPGSQL_EXPR`` parses a PL/pgSQL expression, such as
    ``a + 1``, and returns a ``SelectStmt`` with the expression as its only target. ``ParseMode.TYPE_NAME`` parses a
    type name and returns a ``List`` node with the parts of the name. :func:`~postgast.parse_plpgsql` gives each
    expression in a function body with its ``parseMode`` value. Pass that value as *mode* to parse the expression.

    The other arguments set the PostgreSQL settings that change how the scanner reads string literals. The defaults
    match the defaults of PostgreSQL.

    Args:
        query: A SQL query string.
        mode: The kind of text in *query*. A plain integer from the ``parseMode`` of a PL/pgSQL expression is valid.
        standard_conforming_strings: With ``False``, a backslash in an ordinary string literal is an escape character,
            as with ``SET standard_conforming_strings = off``.
        backslash_quote: With ``False``, ``\'`` is not a valid quote in a string literal, as with
            ``SET backslash_quote = off``.
        escape_string_warning: The value of the ``escape_string_warning`` setting.

    Returns:
        A ``ParseResult`` protobuf message with ``version`` (int) and ``stmts`` (list of ``RawStmt``) fields.

    Raises:
        PgQueryError: If the query contains a syntax error.
        ValueError: If *mode* is not a valid :class:`~postgast.ParseMode` value.

    Example:
        >>> tree = parse("SELECT id, name FROM users WHERE active = true")
        >>> len(tree.stmts)
        1
        >>> tree.stmts[0].stmt.HasField("select_stmt")
        True
        >>> expr = parse("a + 1", mode=ParseMode.PLPGSQL_EXPR)
        >>> expr.stmts[0].stmt.select_stmt.target_list[0].res_target.val.HasField("a_expr")
        True
    """
    options = parser_options(
        mode,
        standard_conforming_strings=standard_conforming_strings,
        backslash_quote=backslash_quote,
        escape_string_warning=escape_string_warning,
    )
    query_bytes = query.encode("utf-8")
    if options == 0:
        result = lib.pg_query_parse_protobuf(query_bytes)
    else:
        result = lib.pg_query_parse_protobuf_opts(query_bytes, options)
    try:
        check_error(result)
        pbuf = result.parse_tree
        data = ctypes.string_at(pbuf.data, pbuf.len)
        return ParseResult.FromString(data)
    finally:
        lib.pg_query_free_protobuf_parse_result(result)
