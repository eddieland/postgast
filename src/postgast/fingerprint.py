"""SQL query fingerprinting via libpg_query."""

from __future__ import annotations

from typing import Final, NamedTuple

from postgast.errors import check_error
from postgast.native import lib
from postgast.options import ParseMode, parser_options

_RANGEVAR_IGNORE_ALIASES: Final = 1 << 0
_RANGEVAR_INCLUDE_SCHEMA: Final = 1 << 1
_FULL_RELNAME: Final = 1 << 4


class FingerprintResult(NamedTuple):
    """Result of fingerprinting a SQL query.

    Attributes:
        fingerprint: The uint64 numeric hash.
        hex: The hexadecimal string representation of the fingerprint.
    """

    fingerprint: int
    hex: str


def fingerprint(
    query: str,
    *,
    ignore_aliases: bool = False,
    include_schema: bool = False,
    full_relname: bool = False,
    mode: ParseMode | int = ParseMode.DEFAULT,
    standard_conforming_strings: bool = True,
    backslash_quote: bool = True,
    escape_string_warning: bool = True,
) -> FingerprintResult:
    """Compute a structural fingerprint of a SQL query.

    Calls libpg_query's ``pg_query_fingerprint`` to produce a hash that identifies structurally equivalent queries
    regardless of literal values. With an option that is not the default, the function calls
    ``pg_query_fingerprint_opts``.

    By default, the fingerprint follows the query ID rules of PostgreSQL 18 for each table reference:

    - It ignores the schema name in ``SELECT`` and DML statements. ``a.t`` and ``b.t`` get the same fingerprint.
    - When a table has an alias, it uses the alias and ignores the table name.
    - It ignores each run of two or more digits in a table name. ``orders_2024_01`` and ``orders_2025_12`` get the same
      fingerprint.

    The keyword arguments change these rules. ``ignore_aliases=True, include_schema=True`` gives the fingerprint of
    libpg_query 17 and earlier.

    Args:
        query: A SQL query string.
        ignore_aliases: Use the table name, and ignore the alias.
        include_schema: Use the schema name in ``SELECT`` and DML statements. Utility statements always use it.
        full_relname: Use the full table name, digits included.
        mode: The kind of text in *query*, as for :func:`~postgast.parse`.
        standard_conforming_strings: The value of the PostgreSQL setting, as for :func:`~postgast.parse`.
        backslash_quote: The value of the PostgreSQL setting, as for :func:`~postgast.parse`.
        escape_string_warning: The value of the PostgreSQL setting, as for :func:`~postgast.parse`.

    Returns:
        A ``FingerprintResult`` containing the numeric fingerprint and its hex string representation.

    Raises:
        PgQueryError: If the query cannot be parsed.
        ValueError: If *mode* is not a valid :class:`~postgast.ParseMode` value.

    Example:
        >>> result = fingerprint("SELECT * FROM users WHERE id = 1")
        >>> result.hex  # doctest: +SKIP
        '0ca858a0484f5826'
        >>> result == fingerprint("SELECT * FROM users WHERE id = 2")
        True
        >>> fingerprint("SELECT * FROM a.t") == fingerprint("SELECT * FROM b.t")
        True
        >>> fingerprint("SELECT * FROM a.t", include_schema=True) == fingerprint(
        ...     "SELECT * FROM b.t", include_schema=True
        ... )
        False
    """
    fingerprint_options = 0
    if ignore_aliases:
        fingerprint_options |= _RANGEVAR_IGNORE_ALIASES
    if include_schema:
        fingerprint_options |= _RANGEVAR_INCLUDE_SCHEMA
    if full_relname:
        fingerprint_options |= _FULL_RELNAME
    options = parser_options(
        mode,
        standard_conforming_strings=standard_conforming_strings,
        backslash_quote=backslash_quote,
        escape_string_warning=escape_string_warning,
    )

    query_bytes = query.encode("utf-8")
    if options == 0 and fingerprint_options == 0:
        result = lib.pg_query_fingerprint(query_bytes)
    else:
        result = lib.pg_query_fingerprint_opts(query_bytes, options, fingerprint_options)
    try:
        check_error(result)
        hex_str: bytes = result.fingerprint_str
        return FingerprintResult(fingerprint=result.fingerprint, hex=hex_str.decode("utf-8"))
    finally:
        lib.pg_query_free_fingerprint_result(result)
