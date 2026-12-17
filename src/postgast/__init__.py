"""Python bindings to libpg_query via ctypes."""

from postgast import pg_query_pb2
from postgast.deparse import deparse
from postgast.dependencies import ObjectRef, StatementDependencies, statement_dependencies
from postgast.errors import FormatCheckError, PgQueryError
from postgast.fingerprint import FingerprintResult, fingerprint
from postgast.format import format_sql
from postgast.helpers import (
    FunctionIdentity,
    IndexIdentity,
    MatviewIdentity,
    PolicyIdentity,
    SchemaIdentity,
    SequenceIdentity,
    StatementInfo,
    TriggerIdentity,
    ViewIdentity,
    classify_statement,
    ensure_if_exists,
    ensure_if_not_exists,
    ensure_or_replace,
    extract_columns,
    extract_function_identity,
    extract_functions,
    extract_index_identity,
    extract_matview_identity,
    extract_policy_identity,
    extract_schema_identity,
    extract_sequence_identity,
    extract_tables,
    extract_trigger_identity,
    extract_view_identity,
    find_nodes,
    set_if_exists,
    set_if_not_exists,
    set_or_replace,
    to_drop,
)
from postgast.keywords import (
    ALL_KEYWORDS,
    COL_NAME_KEYWORDS,
    RESERVED_KEYWORDS,
    TYPE_FUNC_NAME_KEYWORDS,
    UNRESERVED_KEYWORDS,
)
from postgast.locks import LockMode, RelationLock, StatementLocks, statement_locks
from postgast.nodes import AstNode, wrap
from postgast.normalize import normalize
from postgast.offsets import OffsetMap, char_index
from postgast.options import ParseMode
from postgast.parse import parse
from postgast.pg_query_pb2 import ParseResult
from postgast.plpgsql import parse_plpgsql
from postgast.precedence import Assoc, Precedence, Side, needs_parens, precedence_of
from postgast.quote import quote_ident
from postgast.scan import scan
from postgast.split import split, split_slices
from postgast.summary import summary
from postgast.transform import Ancestor, Transformer
from postgast.version import (
    LIBPG_QUERY_PATH,
    LIBPG_QUERY_VERSION,
    PG_VERSION,
    PG_VERSION_NUM,
    VersionInfo,
    __version__,
    version_info,
)
from postgast.walk import TypedVisitor, Visitor, unwrap_node, walk, walk_typed

__all__ = [
    "__version__",
    "ALL_KEYWORDS",
    "Ancestor",
    "Assoc",
    "AstNode",
    "char_index",
    "classify_statement",
    "COL_NAME_KEYWORDS",
    "deparse",
    "ensure_if_exists",
    "ensure_if_not_exists",
    "ensure_or_replace",
    "extract_columns",
    "extract_function_identity",
    "extract_functions",
    "extract_index_identity",
    "extract_matview_identity",
    "extract_policy_identity",
    "extract_schema_identity",
    "extract_sequence_identity",
    "extract_tables",
    "extract_trigger_identity",
    "extract_view_identity",
    "find_nodes",
    "fingerprint",
    "FingerprintResult",
    "FormatCheckError",
    "format_sql",
    "FunctionIdentity",
    "IndexIdentity",
    "LIBPG_QUERY_PATH",
    "LIBPG_QUERY_VERSION",
    "LockMode",
    "MatviewIdentity",
    "needs_parens",
    "normalize",
    "ObjectRef",
    "OffsetMap",
    "parse_plpgsql",
    "parse",
    "ParseMode",
    "ParseResult",
    "pg_query_pb2",
    "PG_VERSION",
    "PG_VERSION_NUM",
    "PgQueryError",
    "PolicyIdentity",
    "precedence_of",
    "Precedence",
    "quote_ident",
    "RelationLock",
    "RESERVED_KEYWORDS",
    "scan",
    "SchemaIdentity",
    "SequenceIdentity",
    "set_if_exists",
    "set_if_not_exists",
    "set_or_replace",
    "Side",
    "split",
    "split_slices",
    "StatementDependencies",
    "statement_dependencies",
    "StatementInfo",
    "statement_locks",
    "StatementLocks",
    "summary",
    "to_drop",
    "Transformer",
    "TriggerIdentity",
    "TYPE_FUNC_NAME_KEYWORDS",
    "TypedVisitor",
    "UNRESERVED_KEYWORDS",
    "unwrap_node",
    "version_info",
    "VersionInfo",
    "ViewIdentity",
    "Visitor",
    "walk_typed",
    "walk",
    "wrap",
]
