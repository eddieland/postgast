import re
from importlib.metadata import PackageNotFoundError, version
from unittest.mock import patch

import postgast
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
