"""Query summary via libpg_query."""

from __future__ import annotations

import ctypes

from postgast.errors import check_error
from postgast.native import lib
from postgast.options import ParseMode, parser_options
from postgast.pg_query_pb2 import SummaryResult


def summary(
    query: str,
    *,
    truncate_limit: int = -1,
    mode: ParseMode | int = ParseMode.DEFAULT,
    standard_conforming_strings: bool = True,
    backslash_quote: bool = True,
    escape_string_warning: bool = True,
) -> SummaryResult:
    """Summarize the tables, functions, and filter columns that a SQL query uses.

    Calls libpg_query's ``pg_query_summary``. Unlike ``extract_tables``, the result does not list CTE references as
    tables. Each table has a context (``Select``, ``DML``, ``DDL``, or ``Call``) that tells how the statement uses it.

    Args:
        query: A SQL query string. It can hold more than one statement.
        truncate_limit: The maximum length of ``truncated_query`` in the result. libpg_query replaces parts of the
            query with ``...`` to fit the limit. The default ``-1`` leaves ``truncated_query`` empty.
        mode: The kind of text in *query*, as for :func:`~postgast.parse`.
        standard_conforming_strings: The value of the PostgreSQL setting, as for :func:`~postgast.parse`.
        backslash_quote: The value of the PostgreSQL setting, as for :func:`~postgast.parse`.
        escape_string_warning: The value of the PostgreSQL setting, as for :func:`~postgast.parse`.

    Returns:
        A ``SummaryResult`` protobuf message with the fields ``tables``, ``aliases``, ``cte_names``, ``functions``,
        ``filter_columns``, ``statement_types``, and ``truncated_query``.

    Raises:
        PgQueryError: If the query contains a syntax error.
        ValueError: If *mode* is not a valid :class:`~postgast.ParseMode` value.

    Example:
        >>> result = summary("WITH c AS (SELECT 1) SELECT * FROM c JOIN public.users u ON true")
        >>> [(t.schema_name, t.table_name) for t in result.tables]
        [('public', 'users')]
        >>> list(result.cte_names)
        ['c']
    """
    options = parser_options(
        mode,
        standard_conforming_strings=standard_conforming_strings,
        backslash_quote=backslash_quote,
        escape_string_warning=escape_string_warning,
    )
    result = lib.pg_query_summary(query.encode("utf-8"), options, truncate_limit)
    try:
        check_error(result)
        pbuf = result.summary
        data = ctypes.string_at(pbuf.data, pbuf.len)
        return SummaryResult.FromString(data)
    finally:
        lib.pg_query_free_summary_parse_result(result)
