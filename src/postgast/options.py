"""Parser options for the libpg_query functions that take a ``parser_options`` bit mask."""

from __future__ import annotations

from enum import IntEnum
from typing import Final

#: Bits of the mask that hold the parse mode (``PG_QUERY_PARSE_MODE_BITMASK``).
_PARSE_MODE_BITMASK: Final = 0x0F
_DISABLE_BACKSLASH_QUOTE: Final = 16
_DISABLE_STANDARD_CONFORMING_STRINGS: Final = 32
_DISABLE_ESCAPE_STRING_WARNING: Final = 64


class ParseMode(IntEnum):
    """The kind of text that :func:`~postgast.parse` reads.

    The values match ``PgQueryParseMode`` in ``pg_query.h`` and the ``parseMode`` value of each expression that
    :func:`~postgast.parse_plpgsql` returns, so ``ParseMode(expr["parseMode"])`` gives the mode for an expression.
    """

    #: One or more complete SQL statements.
    DEFAULT = 0
    #: A type name, such as ``numeric(10,2)[]``.
    TYPE_NAME = 1
    #: A PL/pgSQL expression, such as ``a + 1``.
    PLPGSQL_EXPR = 2
    #: A PL/pgSQL assignment to a plain variable, such as ``x := y + 1``.
    PLPGSQL_ASSIGN1 = 3
    #: A PL/pgSQL assignment to a two-part name, such as ``rec.field := 1``.
    PLPGSQL_ASSIGN2 = 4
    #: A PL/pgSQL assignment to a three-part name, such as ``blk.rec.field := 1``.
    PLPGSQL_ASSIGN3 = 5


def parser_options(
    mode: ParseMode | int,
    *,
    standard_conforming_strings: bool,
    backslash_quote: bool,
    escape_string_warning: bool,
) -> int:
    """Build the ``parser_options`` bit mask for libpg_query.

    Args:
        mode: The parse mode. A plain integer must be a valid :class:`ParseMode` value.
        standard_conforming_strings: The value of the PostgreSQL setting of the same name.
        backslash_quote: The value of the PostgreSQL setting of the same name.
        escape_string_warning: The value of the PostgreSQL setting of the same name.

    Returns:
        The bit mask.

    Raises:
        ValueError: If *mode* is not a valid :class:`ParseMode` value.
    """
    options = int(ParseMode(mode)) & _PARSE_MODE_BITMASK
    if not backslash_quote:
        options |= _DISABLE_BACKSLASH_QUOTE
    if not standard_conforming_strings:
        options |= _DISABLE_STANDARD_CONFORMING_STRINGS
    if not escape_string_warning:
        options |= _DISABLE_ESCAPE_STRING_WARNING
    return options
