"""Version of postgast and of the PostgreSQL parser inside libpg_query."""

from importlib.metadata import PackageNotFoundError, version
from typing import Final

from postgast.parse import parse


def _package_version() -> str:
    """Return the version in the installed package metadata.

    Returns:
        The version string, or ``"0.0.0+unknown"`` when the source tree runs without an installed package.
    """
    try:
        return version("postgast")
    except PackageNotFoundError:
        return "0.0.0+unknown"


#: The postgast release, such as ``"0.4.0"``.
__version__: Final = _package_version()

#: The version of the PostgreSQL parser as an integer, such as ``180006`` for PostgreSQL 18.6. The loaded libpg_query
#: library reports this value. Compare it with the ``server_version_num`` setting of a PostgreSQL server.
PG_VERSION_NUM: Final[int] = parse("").version

#: The version of the PostgreSQL parser as a string, such as ``"18.6"``.
PG_VERSION: Final = f"{PG_VERSION_NUM // 10000}.{PG_VERSION_NUM % 10000}"
