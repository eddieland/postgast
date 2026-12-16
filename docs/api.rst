API Reference
=============

Core Functions
--------------

.. autofunction:: postgast.parse

.. autofunction:: postgast.deparse

.. autofunction:: postgast.normalize

.. autofunction:: postgast.fingerprint

.. autofunction:: postgast.split

.. autofunction:: postgast.scan

.. autofunction:: postgast.summary

Tree Walking
------------

.. autofunction:: postgast.walk

.. autoclass:: postgast.Visitor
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
