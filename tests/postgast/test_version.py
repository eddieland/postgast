import platform
import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from unittest.mock import patch

import google.protobuf
import pytest

import postgast
from postgast import native
from postgast import version as version_module


def test_version_matches_package_metadata():
    assert postgast.__version__ == version("postgast")


def test_version_without_package_metadata():
    with patch.object(version_module, "version", side_effect=PackageNotFoundError):
        assert version_module._package_version() == "0.0.0+unknown"  # pyright: ignore[reportPrivateUsage]


def test_pg_version_num_matches_parse_result():
    assert postgast.parse("SELECT 1").version == postgast.PG_VERSION_NUM
    assert postgast.PG_VERSION_NUM >= 100000


def test_pg_version_matches_pg_version_num():
    assert re.fullmatch(r"\d+\.\d+", postgast.PG_VERSION)
    major, minor = (int(part) for part in postgast.PG_VERSION.split("."))
    assert major * 10000 + minor == postgast.PG_VERSION_NUM


def test_libpg_query_version_matches_vendored_makefile():
    makefile = Path(__file__).parents[2] / "vendor" / "libpg_query" / "Makefile"
    if not makefile.is_file():
        pytest.skip("vendor/libpg_query is not checked out")
    match = re.search(r"^VERSION = (\S+)$", makefile.read_text(encoding="utf-8"), re.MULTILINE)
    assert match is not None
    assert match.group(1) == postgast.LIBPG_QUERY_VERSION


def test_libpg_query_version_has_pg_major_version():
    assert postgast.LIBPG_QUERY_VERSION.split(".")[0] == postgast.PG_VERSION.split(".")[0]


def test_libpg_query_path_names_loaded_library():
    assert native.lib_path == postgast.LIBPG_QUERY_PATH
    assert "pg_query" in postgast.LIBPG_QUERY_PATH


def test_version_info_matches_constants():
    info = postgast.version_info()
    assert isinstance(info, postgast.VersionInfo)
    assert info.postgast == postgast.__version__
    assert info.postgresql == postgast.PG_VERSION
    assert info.libpg_query == postgast.LIBPG_QUERY_VERSION
    assert info.libpg_query_path == postgast.LIBPG_QUERY_PATH
    assert info.libpg_query_bundled is native.lib_is_bundled
    assert info.protobuf == google.protobuf.__version__
    assert info.python == platform.python_version()
    assert info.implementation == platform.python_implementation()
    assert info.platform == platform.platform()


def test_version_info_str_has_one_line_for_each_field():
    info = postgast.version_info()
    lines = str(info).splitlines()
    assert [line.split(": ", 1)[0] for line in lines] == list(postgast.VersionInfo._fields)
    assert f"postgast: {postgast.__version__}" in lines
