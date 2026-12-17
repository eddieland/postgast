"""SQL query normalization via libpg_query."""

from __future__ import annotations

from postgast.errors import check_error
from postgast.native import lib


def normalize(query: str, *, utility_only: bool = False) -> str:
    """Normalize a SQL query by replacing literal constants with placeholders.

    Calls libpg_query's ``pg_query_normalize`` to replace literal values (strings, numbers, etc.) with parameter
    placeholders (``$1``, ``$2``, ...). This is useful for grouping structurally equivalent queries.

    With ``utility_only=True``, the function calls ``pg_query_normalize_utility`` instead. That function replaces only
    the constants in utility statements that can hold a secret: role passwords (``CREATE ROLE``, ``ALTER ROLE``),
    user mapping options, the connection string of a subscription, and the ``NOTIFY`` payload. It does not change
    ``SELECT``, ``INSERT``, ``UPDATE``, ``DELETE``, ``MERGE``, ``SET``, ``COPY``, ``CALL``, ``DO``, or the options of
    ``CREATE FUNCTION``. Use it to remove secrets from logged DDL and keep the other values.

    Args:
        query: A SQL query string.
        utility_only: When ``True``, replace only the constants that ``pg_query_normalize_utility`` replaces.

    Returns:
        The normalized query with constants replaced by positional placeholders.

    Raises:
        PgQueryError: If the query cannot be parsed.

    Example:
        >>> normalize("SELECT * FROM users WHERE id = 42 AND name = 'Alice'")
        'SELECT * FROM users WHERE id = $1 AND name = $2'
        >>> normalize("ALTER ROLE app PASSWORD 'secret'; SELECT 1", utility_only=True)
        'ALTER ROLE app PASSWORD $1; SELECT 1'
    """
    normalize_fn = lib.pg_query_normalize_utility if utility_only else lib.pg_query_normalize
    result = normalize_fn(query.encode("utf-8"))
    try:
        check_error(result)
        normalized: bytes = result.normalized_query
        return normalized.decode("utf-8")
    finally:
        lib.pg_query_free_normalize_result(result)
