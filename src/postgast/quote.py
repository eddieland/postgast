"""Quote SQL identifiers the way PostgreSQL does."""

from __future__ import annotations

import re
from typing import Final

from postgast.keywords import ALL_KEYWORDS, UNRESERVED_KEYWORDS

#: Identifier text that PostgreSQL reads back unchanged without double quotes, if it is not a keyword.
_PLAIN_IDENTIFIER: Final = re.compile(r"[a-z_][a-z0-9_]*")

#: Keywords that need double quotes as an identifier in some position.
_QUOTED_KEYWORDS: Final = ALL_KEYWORDS - UNRESERVED_KEYWORDS


def quote_ident(name: str) -> str:
    """Return *name* as a SQL identifier, in double quotes only when PostgreSQL requires them.

    The rules match the ``quote_ident()`` function of PostgreSQL. A name needs no quotes when it starts with a lowercase
    ASCII letter or an underscore, holds only lowercase ASCII letters, digits, and underscores, and is not a keyword.
    An unreserved keyword also needs no quotes. Other keywords need quotes, because PostgreSQL rejects them as a name in
    some positions. A double quote in the name is doubled.

    Args:
        name: The identifier text, as PostgreSQL stores it (case sensitive).

    Returns:
        The identifier, safe to put in SQL text.

    Examples:
        >>> from postgast import quote_ident
        >>> quote_ident("orders")
        'orders'
        >>> quote_ident("Orders")
        '"Orders"'
        >>> quote_ident("select")
        '"select"'
        >>> quote_ident("name")
        'name'
        >>> quote_ident('a"b')
        '"a""b"'
    """
    if _PLAIN_IDENTIFIER.fullmatch(name) and name not in _QUOTED_KEYWORDS:
        return name
    return '"' + name.replace('"', '""') + '"'
