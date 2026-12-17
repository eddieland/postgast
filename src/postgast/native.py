"""Low-level ctypes bindings to libpg_query.

This module loads the libpg_query shared library via ctypes, defines C struct bindings for all result types, and
declares function signatures. It is an internal module — use the public postgast API instead.
"""

import ctypes
import ctypes.util
import platform
from ctypes import POINTER, Structure, c_bool, c_char_p, c_int, c_size_t, c_uint64, c_void_p
from pathlib import Path
from typing import Final

_VENDORED_LIB_NAMES: Final = {
    "Linux": "libpg_query.so",
    "Darwin": "libpg_query.dylib",
    "Windows": "pg_query.dll",
}


def _load_libpg_query() -> tuple[ctypes.CDLL, str, bool]:
    """Load the libpg_query shared library.

    Checks for a vendored copy bundled alongside this module first, then falls back to ctypes.util.find_library for
    system-installed libraries.

    Returns:
        The loaded CDLL instance, the path that ctypes loaded, and whether that path is the vendored copy.

    Raises:
        OSError: If libpg_query cannot be found via either method.
    """
    # 1. Try vendored library adjacent to this file.
    lib_name = _VENDORED_LIB_NAMES.get(platform.system())
    if lib_name is not None:
        vendored = Path(__file__).parent / lib_name
        if vendored.is_file():
            return ctypes.CDLL(str(vendored)), str(vendored), True

    # 2. Fall back to system library search.
    path = ctypes.util.find_library("pg_query")
    if path is not None:
        return ctypes.CDLL(path), path, False

    raise OSError(
        "libpg_query shared library not found. "
        "Install postgast from a pre-built wheel (pip install postgast) or "
        "install libpg_query and ensure it is on your library search path "
        "(e.g. LD_LIBRARY_PATH on Linux, DYLD_LIBRARY_PATH on macOS)."
    )


# ---------------------------------------------------------------------------
# Struct definitions
# ---------------------------------------------------------------------------


class PgQueryError(Structure):
    """Mirrors the C PgQueryError struct."""

    _fields_ = [
        ("message", c_char_p),
        ("funcname", c_char_p),
        ("filename", c_char_p),
        ("lineno", c_int),
        ("cursorpos", c_int),
        ("context", c_char_p),
    ]


class PgQueryProtobuf(Structure):
    """Mirrors the C PgQueryProtobuf struct (len + data).

    Uses ``c_void_p`` for ``data`` instead of ``c_char_p`` because protobuf binary payloads contain embedded null bytes
    and ``c_char_p`` would silently truncate at the first null.
    """

    _fields_ = [
        ("len", c_size_t),
        ("data", c_void_p),
    ]


class PgQueryParseResult(Structure):
    """Result from pg_query_parse (JSON parse tree)."""

    _fields_ = [
        ("parse_tree", c_char_p),
        ("stderr_buffer", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


class PgQueryProtobufParseResult(Structure):
    """Result from pg_query_parse_protobuf (binary protobuf parse tree)."""

    _fields_ = [
        ("parse_tree", PgQueryProtobuf),
        ("stderr_buffer", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


class PgQuerySummaryParseResult(Structure):
    """Result from pg_query_summary (binary protobuf ``SummaryResult``)."""

    _fields_ = [
        ("summary", PgQueryProtobuf),
        ("stderr_buffer", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


class PgQueryNormalizeResult(Structure):
    """Result from pg_query_normalize."""

    _fields_ = [
        ("normalized_query", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


class PgQueryFingerprintResult(Structure):
    """Result from pg_query_fingerprint."""

    _fields_ = [
        ("fingerprint", c_uint64),
        ("fingerprint_str", c_char_p),
        ("stderr_buffer", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


class PgQueryScanResult(Structure):
    """Result from pg_query_scan (binary protobuf scan tokens)."""

    _fields_ = [
        ("pbuf", PgQueryProtobuf),
        ("stderr_buffer", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


class PgQuerySplitStmt(Structure):
    """Mirrors the C PgQuerySplitStmt struct."""

    _fields_ = [
        ("stmt_location", c_int),
        ("stmt_len", c_int),
    ]


class PgQuerySplitResult(Structure):
    """Result from pg_query_split_with_scanner."""

    _fields_ = [
        ("stmts", POINTER(POINTER(PgQuerySplitStmt))),
        ("n_stmts", c_int),
        ("stderr_buffer", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


class PgQueryDeparseResult(Structure):
    """Result from pg_query_deparse_protobuf."""

    _fields_ = [
        ("query", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


class PostgresDeparseComment(Structure):
    """Mirrors the C PostgresDeparseComment struct from postgres_deparse.h."""

    _fields_ = [
        ("match_location", c_int),
        ("newlines_before_comment", c_int),
        ("newlines_after_comment", c_int),
        ("str", c_char_p),
    ]


class PostgresDeparseOpts(Structure):
    """Mirrors the C PostgresDeparseOpts struct from postgres_deparse.h. It is passed to the deparser by value."""

    _fields_ = [
        ("comments", POINTER(POINTER(PostgresDeparseComment))),
        ("comment_count", c_size_t),
        ("pretty_print", c_bool),
        ("indent_size", c_int),
        ("max_line_length", c_int),
        ("trailing_newline", c_bool),
        ("commas_start_of_line", c_bool),
    ]


class PgQueryDeparseCommentsResult(Structure):
    """Result from pg_query_deparse_comments_for_query."""

    _fields_ = [
        ("comments", POINTER(POINTER(PostgresDeparseComment))),
        ("comment_count", c_size_t),
        ("error", POINTER(PgQueryError)),
    ]


class PgQueryPlpgsqlParseResult(Structure):
    """Result from pg_query_parse_plpgsql (JSON PL/pgSQL parse tree)."""

    _fields_ = [
        ("plpgsql_funcs", c_char_p),
        ("error", POINTER(PgQueryError)),
    ]


# ---------------------------------------------------------------------------
# Load library and declare function signatures
# ---------------------------------------------------------------------------

lib, lib_path, lib_is_bundled = _load_libpg_query()

# -- Core functions --

lib.pg_query_parse.argtypes = [c_char_p]
lib.pg_query_parse.restype = PgQueryParseResult

lib.pg_query_parse_protobuf.argtypes = [c_char_p]
lib.pg_query_parse_protobuf.restype = PgQueryProtobufParseResult

lib.pg_query_parse_protobuf_opts.argtypes = [c_char_p, c_int]
lib.pg_query_parse_protobuf_opts.restype = PgQueryProtobufParseResult

lib.pg_query_normalize.argtypes = [c_char_p]
lib.pg_query_normalize.restype = PgQueryNormalizeResult

lib.pg_query_normalize_utility.argtypes = [c_char_p]
lib.pg_query_normalize_utility.restype = PgQueryNormalizeResult

lib.pg_query_fingerprint.argtypes = [c_char_p]
lib.pg_query_fingerprint.restype = PgQueryFingerprintResult

lib.pg_query_fingerprint_opts.argtypes = [c_char_p, c_int, c_int]
lib.pg_query_fingerprint_opts.restype = PgQueryFingerprintResult

lib.pg_query_scan.argtypes = [c_char_p]
lib.pg_query_scan.restype = PgQueryScanResult

lib.pg_query_split_with_scanner.argtypes = [c_char_p]
lib.pg_query_split_with_scanner.restype = PgQuerySplitResult

lib.pg_query_split_with_parser.argtypes = [c_char_p]
lib.pg_query_split_with_parser.restype = PgQuerySplitResult

lib.pg_query_deparse_protobuf.argtypes = [PgQueryProtobuf]
lib.pg_query_deparse_protobuf.restype = PgQueryDeparseResult

lib.pg_query_deparse_protobuf_opts.argtypes = [PgQueryProtobuf, PostgresDeparseOpts]
lib.pg_query_deparse_protobuf_opts.restype = PgQueryDeparseResult

lib.pg_query_deparse_comments_for_query.argtypes = [c_char_p]
lib.pg_query_deparse_comments_for_query.restype = PgQueryDeparseCommentsResult

lib.pg_query_parse_plpgsql.argtypes = [c_char_p]
lib.pg_query_parse_plpgsql.restype = PgQueryPlpgsqlParseResult

lib.pg_query_summary.argtypes = [c_char_p, c_int, c_int]
lib.pg_query_summary.restype = PgQuerySummaryParseResult

# -- Free functions --

lib.pg_query_free_parse_result.argtypes = [PgQueryParseResult]
lib.pg_query_free_parse_result.restype = None

lib.pg_query_free_protobuf_parse_result.argtypes = [PgQueryProtobufParseResult]
lib.pg_query_free_protobuf_parse_result.restype = None

lib.pg_query_free_normalize_result.argtypes = [PgQueryNormalizeResult]
lib.pg_query_free_normalize_result.restype = None

lib.pg_query_free_fingerprint_result.argtypes = [PgQueryFingerprintResult]
lib.pg_query_free_fingerprint_result.restype = None

lib.pg_query_free_scan_result.argtypes = [PgQueryScanResult]
lib.pg_query_free_scan_result.restype = None

lib.pg_query_free_split_result.argtypes = [PgQuerySplitResult]
lib.pg_query_free_split_result.restype = None

lib.pg_query_free_deparse_result.argtypes = [PgQueryDeparseResult]
lib.pg_query_free_deparse_result.restype = None

lib.pg_query_free_deparse_comments_result.argtypes = [PgQueryDeparseCommentsResult]
lib.pg_query_free_deparse_comments_result.restype = None

lib.pg_query_free_plpgsql_parse_result.argtypes = [PgQueryPlpgsqlParseResult]
lib.pg_query_free_plpgsql_parse_result.restype = None

lib.pg_query_free_summary_parse_result.argtypes = [PgQuerySummaryParseResult]
lib.pg_query_free_summary_parse_result.restype = None
