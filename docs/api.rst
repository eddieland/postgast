API Reference
=============

Core Functions
--------------

.. autofunction:: postgast.parse

.. autoclass:: postgast.ParseMode
   :members:
   :undoc-members:

.. autofunction:: postgast.deparse

.. autofunction:: postgast.normalize

.. autofunction:: postgast.fingerprint

.. autofunction:: postgast.split

.. autofunction:: postgast.split_slices

.. autofunction:: postgast.scan

.. autofunction:: postgast.summary

Tree Walking
------------

.. autofunction:: postgast.walk

.. autoclass:: postgast.Visitor
   :members:

.. autoclass:: postgast.Transformer
   :members:

.. autoclass:: postgast.Ancestor

Typed Nodes
-----------

.. autofunction:: postgast.wrap

.. autoclass:: postgast.AstNode
   :members:

AST Helpers
-----------

.. autofunction:: postgast.find_nodes

.. autofunction:: postgast.extract_tables

.. autofunction:: postgast.extract_columns

.. autofunction:: postgast.extract_functions

.. autofunction:: postgast.extract_function_identity

.. autofunction:: postgast.extract_trigger_identity

.. autofunction:: postgast.extract_matview_identity

.. autofunction:: postgast.extract_policy_identity

DDL Helpers
-----------

.. autofunction:: postgast.set_or_replace

.. autofunction:: postgast.ensure_or_replace

.. autofunction:: postgast.to_drop

DDL Analysis
------------

.. autofunction:: postgast.statement_locks

.. autoclass:: postgast.LockMode
   :members: label, blocks_reads, blocks_writes

.. autoclass:: postgast.StatementLocks
   :members: strongest

.. autoclass:: postgast.RelationLock

.. autofunction:: postgast.statement_dependencies

.. autoclass:: postgast.StatementDependencies

.. autoclass:: postgast.ObjectRef

Positions
---------

.. autoclass:: postgast.OffsetMap
   :members:

.. autofunction:: postgast.char_index

Keywords and Identifiers
------------------------

.. autofunction:: postgast.quote_ident

.. py:data:: postgast.UNRESERVED_KEYWORDS
   :type: frozenset[str]

   Keywords that are valid as any identifier.

.. py:data:: postgast.COL_NAME_KEYWORDS
   :type: frozenset[str]

   Keywords that are valid as a column name or table name, but not as a function name or type name.

.. py:data:: postgast.TYPE_FUNC_NAME_KEYWORDS
   :type: frozenset[str]

   Keywords that are valid as a function name or type name, but not as a column name or table name.

.. py:data:: postgast.RESERVED_KEYWORDS
   :type: frozenset[str]

   Keywords that are valid as an identifier only in double quotes.

.. py:data:: postgast.ALL_KEYWORDS
   :type: frozenset[str]

   Every keyword in the four categories. ``scripts/generate_keywords.py`` generates the sets from the ``kwlist.h`` of
   the vendored PostgreSQL parser.

Version
-------

.. py:data:: postgast.__version__
   :type: str

   The postgast release, such as ``"0.4.0"``.

.. py:data:: postgast.PG_VERSION
   :type: str

   The version of the PostgreSQL parser as a string, such as ``"18.6"``.

.. py:data:: postgast.PG_VERSION_NUM
   :type: int

   The version of the PostgreSQL parser as an integer, such as ``180006`` for PostgreSQL 18.6. The loaded libpg_query
   library reports this value. Compare it with the ``server_version_num`` setting of a PostgreSQL server.

.. py:data:: postgast.LIBPG_QUERY_VERSION
   :type: str

   The libpg_query release that postgast vendors and builds into each wheel, such as ``"18.1.0"``. The library does not
   report this value. A libpg_query that the system provides in place of the bundled one can have another version.

.. py:data:: postgast.LIBPG_QUERY_PATH
   :type: str

   The path of the libpg_query library that postgast loaded. The value is a file path for the bundled library. For a
   library that the system provides, the value is the name or the path that ``ctypes.util.find_library`` returns.

.. autofunction:: postgast.version_info

.. autoclass:: postgast.VersionInfo
   :members:

Types
-----

.. autoclass:: postgast.FingerprintResult

.. autoclass:: postgast.FunctionIdentity

.. autoclass:: postgast.TriggerIdentity

.. autoclass:: postgast.MatviewIdentity

.. autoclass:: postgast.PolicyIdentity

Exceptions
----------

.. autoclass:: postgast.PgQueryError
   :members:

.. autoclass:: postgast.FormatCheckError
   :members:
