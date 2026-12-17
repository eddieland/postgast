"""SQL statement splitting via libpg_query."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Literal

from postgast.errors import check_error
from postgast.native import lib
from postgast.offsets import OffsetMap

if TYPE_CHECKING:
    from collections.abc import Sequence

_SPLIT_METHODS: Final = {
    "scanner": lib.pg_query_split_with_scanner,
    "parser": lib.pg_query_split_with_parser,
}


def split(sql: str, *, method: Literal["scanner", "parser"] = "parser") -> list[str]:
    """Split a multi-statement SQL string into individual statements.

    Calls the selected libpg_query split function to split the input into individual SQL statements. The ``"parser"``
    method (default) uses the full PostgreSQL parser for improved accuracy, while ``"scanner"`` uses a faster
    scanner-based approach that tolerates invalid SQL.

    Use :func:`split_slices` to get the position of each statement in *sql*.

    Args:
        sql: A SQL string potentially containing multiple statements.
        method: Which libpg_query splitter to use. ``"parser"`` (default) calls ``pg_query_split_with_parser`` for
            improved accuracy on valid SQL. ``"scanner"`` calls ``pg_query_split_with_scanner``, which tolerates
            malformed SQL but may miss some edge cases.

    Returns:
        A list of individual SQL statement strings.

    Raises:
        PgQueryError: If the SQL causes a parse/scanner error.
        ValueError: If *method* is not ``"scanner"`` or ``"parser"``.

    Example:
        >>> split("SELECT 1; SELECT 2")
        ['SELECT 1', 'SELECT 2']
        >>> split("SELECT 1; SELECT 2", method="scanner")
        ['SELECT 1', ' SELECT 2']
        >>> split("SELECT 'hello;world'")
        ["SELECT 'hello;world'"]
    """
    return [sql[s] for s in split_slices(sql, method=method)]


def split_slices(sql: str, *, method: Literal["scanner", "parser"] = "parser") -> list[slice]:
    """Return the position of each statement in a multi-statement SQL string.

    This function splits *sql* in the same way as :func:`split`. Each item is a ``slice`` of *sql* with character
    indexes, so ``sql[item]`` returns the same text that :func:`split` returns. Use the slices to report a line number
    or to edit the input in place.

    The slices follow the method. With ``"parser"``, a slice starts at the first token of the statement. With
    ``"scanner"``, a slice includes the whitespace and comments before the statement. Neither method includes the
    semicolon.

    Args:
        sql: A SQL string potentially containing multiple statements.
        method: Which libpg_query splitter to use, as for :func:`split`.

    Returns:
        A list of ``slice`` objects, one for each statement, in input order.

    Raises:
        PgQueryError: If the SQL causes a parse/scanner error.
        ValueError: If *method* is not ``"scanner"`` or ``"parser"``.

    Example:
        >>> sql = "SELECT 'ü'; SELECT 2"
        >>> slices = split_slices(sql)
        >>> slices
        [slice(0, 10, None), slice(12, 20, None)]
        >>> [sql[s] for s in slices]
        ["SELECT 'ü'", 'SELECT 2']
    """
    split_fn = _SPLIT_METHODS.get(method)
    if split_fn is None:
        raise ValueError(f"Unknown split method {method!r}; expected 'scanner' or 'parser'")

    sql_bytes = sql.encode("utf-8")
    result = split_fn(sql_bytes)
    try:
        check_error(result)
        ranges: list[tuple[int, int]] = []
        for i in range(result.n_stmts):
            stmt = result.stmts[i].contents
            ranges.append((stmt.stmt_location, stmt.stmt_location + stmt.stmt_len))
    finally:
        lib.pg_query_free_split_result(result)
    return _to_slices(sql, ranges)


def _to_slices(sql: str, ranges: Sequence[tuple[int, int]]) -> list[slice]:
    """Convert UTF-8 byte ranges in *sql* to character slices."""
    offsets = OffsetMap(sql)
    return [offsets.char_slice(start, end) for start, end in ranges]
