"""Version of postgast and of the PostgreSQL parser inside libpg_query."""

import platform
from importlib.metadata import PackageNotFoundError, version
from typing import Final, NamedTuple

import google.protobuf

from postgast.native import lib_is_bundled, lib_path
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

#: The libpg_query release that postgast vendors and builds into each wheel, such as ``"18.1.0"``. The library does not
#: report this value. A libpg_query that the system provides in place of the bundled one can have another version.
LIBPG_QUERY_VERSION: Final = "18.1.0"

#: The path of the libpg_query library that postgast loaded. The value is a file path for the bundled library. For a
#: library that the system provides, the value is the name or the path that ``ctypes.util.find_library`` returns.
LIBPG_QUERY_PATH: Final = lib_path


class VersionInfo(NamedTuple):
    """The versions of postgast and of the software that postgast uses.

    Put the output of ``print(postgast.version_info())`` in a bug report.
    """

    postgast: str
    """The postgast release. Same value as ``postgast.__version__``."""
    postgresql: str
    """The version of the PostgreSQL parser. Same value as ``postgast.PG_VERSION``."""
    libpg_query: str
    """The vendored libpg_query release. This value is correct only when ``libpg_query_bundled`` is ``True``."""
    libpg_query_path: str
    """The path of the loaded libpg_query library. Same value as ``postgast.LIBPG_QUERY_PATH``."""
    libpg_query_bundled: bool
    """``True`` when postgast loaded the library inside the package. ``False`` for a library from the system."""
    protobuf: str
    """The version of the ``protobuf`` runtime."""
    python: str
    """The Python version, such as ``"3.13.1"``."""
    implementation: str
    """The Python implementation, such as ``"CPython"``."""
    platform: str
    """The operating system and the machine type, such as ``"Linux-6.8.0-x86_64-with-glibc2.39"``."""

    def __str__(self) -> str:  # pyright: ignore[reportImplicitOverride]
        """Return one ``name: value`` line for each field."""
        return "\n".join(f"{name}: {value}" for name, value in self._asdict().items())


def version_info() -> VersionInfo:
    """Return the versions of postgast and of the software that postgast uses.

    Returns:
        A ``VersionInfo`` named tuple. ``str()`` of the result gives one ``name: value`` line for each field.

    Example:
        >>> info = version_info()
        >>> info.postgresql == PG_VERSION
        True
    """
    return VersionInfo(
        postgast=__version__,
        postgresql=PG_VERSION,
        libpg_query=LIBPG_QUERY_VERSION,
        libpg_query_path=LIBPG_QUERY_PATH,
        libpg_query_bundled=lib_is_bundled,
        protobuf=google.protobuf.__version__,
        python=platform.python_version(),
        implementation=platform.python_implementation(),
        platform=platform.platform(),
    )
