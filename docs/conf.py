"""Sphinx configuration for postgast documentation."""

import os
from importlib.metadata import metadata
from importlib.metadata import version as package_version

project = "postgast"
author = "Edward Jones"
project_copyright = "2026, eddie.land"

# The installed package's version, which comes from the latest git tag. A build between two tags gives a dev version,
# such as 0.4.1.dev3. The part after `+` is the commit, which the page does not need.
release = package_version(project).partition("+")[0]
version = ".".join(release.split(".")[:2])

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.intersphinx",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx_autodoc_typehints",
    "sphinx_copybutton",
    "sphinx_llms_txt",
    "sphinxext.opengraph",
    # Markdown pages: the changelog page includes CHANGELOG.md.
    "myst_parser",
]

# Napoleon (Google-style docstrings)
napoleon_google_docstring = True
napoleon_numpy_docstring = False

# Theme. The sidebar shows the version, so a reader knows which release the page describes.
html_theme = "furo"
html_title = f"{project} {release}"
html_logo = "logo.png"
html_theme_options = {
    "source_repository": "https://github.com/eddieland/postgast",
    "source_branch": "main",
    "source_directory": "docs/",
}

# Autodoc
autodoc_member_order = "bysource"
autodoc_typehints = "description"

# Autodoc imports postgast with the real libpg_query library. Run `make build-native` before the build. Do not mock
# postgast.native: postgast/version.py calls parse() at import time, and that call never returns on a mock.

# Intersphinx
intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "protobuf": ("https://googleapis.dev/python/protobuf/latest/", None),
}

# Read the Docs serves each version at /<language>/<version>/ and gives its URL here. sphinx-llms-txt and OpenGraph
# write absolute links from it. A local build uses the URL of the stable version.
html_baseurl = os.environ.get("READTHEDOCS_CANONICAL_URL", "https://postgast.readthedocs.io/en/stable/")

# OpenGraph
ogp_site_url = html_baseurl
ogp_site_name = "postgast"
ogp_description_length = 200

# llms.txt
llms_txt_summary = metadata(project)["Summary"]

# MyST: an anchor for each changelog heading.
myst_heading_anchors = 3

# General
exclude_patterns = ["_build"]
