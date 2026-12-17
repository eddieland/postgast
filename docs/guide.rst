User Guide
==========

Parsing
-------

Parse a SQL query into a protobuf AST:

.. code-block:: python

   import postgast

   tree = postgast.parse("SELECT id, name FROM users WHERE active = true")
   # tree.stmts[0] contains the first (and only) statement

The returned ``ParseResult`` is a protobuf message. Each statement in
``tree.stmts`` is a ``RawStmt`` wrapping a ``Node`` oneof.

Deparsing
---------

Convert a parse tree back into SQL text:

.. code-block:: python

   sql = postgast.deparse(tree)
   # "SELECT id, name FROM users WHERE active = true"

``libpg_query`` canonicalizes the deparsed SQL. The result can differ from the
original in whitespace, casing, or parentheses. The meaning stays the same.

``deparse`` takes keyword options for the ``libpg_query`` deparser:

- ``pretty_print=True`` writes the SQL on several lines with indentation.
- ``comments_from`` takes the original SQL text. The comments in that text
  appear in the output, at the node where each comment was in the source. The
  tree must come from that text.
- ``indent_size`` (default 4), ``max_line_length`` (default 80),
  ``trailing_newline``, and ``commas_start_of_line`` change the pretty print
  layout. They have no effect without ``pretty_print=True``.

.. code-block:: python

   sql = "SELECT a, -- first column\n b FROM t"
   print(postgast.deparse(postgast.parse(sql), pretty_print=True, comments_from=sql))
   # SELECT
   #     a,
   #     -- first column
   #     b
   # FROM t

Normalization
-------------

Replace literal constants with positional placeholders:

.. code-block:: python

   postgast.normalize("SELECT * FROM users WHERE id = 42 AND name = 'alice'")
   # => "SELECT * FROM users WHERE id = $1 AND name = $2"

Use normalization to group structurally equivalent queries.

Fingerprinting
--------------

Compute a structural hash that identifies equivalent queries regardless of
literal values:

.. code-block:: python

   fp = postgast.fingerprint("SELECT * FROM users WHERE id = 42")
   fp.fingerprint  # uint64 hash
   fp.hex          # hex string representation

Splitting
---------

Split a multi-statement SQL string into individual statements:

.. code-block:: python

   postgast.split("SELECT 1; SELECT 2;")
   # => ["SELECT 1", "SELECT 2"]

The ``method`` parameter selects one of two methods:

- ``"parser"`` (default) uses the full PostgreSQL parser. It is the accurate
  method.
- ``"scanner"`` is faster. It also accepts invalid SQL.

.. code-block:: python

   postgast.split("SELECT 1; SELECT 2;", method="scanner")
   # => ["SELECT 1", " SELECT 2"]

The ``"parser"`` method returns each statement without the whitespace and
comments before it. The ``"scanner"`` method keeps them. Call ``str.strip`` on
each statement to remove the whitespace.

Scanning
--------

Tokenize a SQL string:

.. code-block:: python

   result = postgast.scan("SELECT 1")
   for token in result.tokens:
       print(token.token, token.keyword_kind, token.start, token.end)

Summarizing
-----------

Summarize the tables, functions, and filter columns that a query uses:

.. code-block:: python

   result = postgast.summary("WITH c AS (SELECT 1) SELECT * FROM c JOIN public.users u ON true")
   for table in result.tables:
       print(table.schema_name, table.table_name, table.context)  # public users Select
   print(list(result.cte_names))  # ['c']

Unlike ``extract_tables``, ``summary`` does not list CTE references as tables.
Each table has a context: ``Select``, ``DML``, ``DDL``, or ``Call``. The result
also holds ``aliases``, ``functions``, ``filter_columns``, and
``statement_types``.

Set ``truncate_limit`` to get a short form of the query in
``truncated_query``:

.. code-block:: python

   result = postgast.summary("SELECT a, b, c, d, e, f FROM xyz WHERE a = b", truncate_limit=40)
   result.truncated_query  # 'SELECT ... FROM xyz WHERE a = b'

Lock Levels
-----------

Find the lock that each DDL statement takes, and whether it rewrites the table:

.. code-block:: python

   tree = postgast.parse("ALTER TABLE users ADD COLUMN token uuid DEFAULT gen_random_uuid()")
   (result,) = postgast.statement_locks(tree)
   for lock in result.relations:
       print(lock.name, lock.mode.label, lock.rewrite, lock.scan)  # users ACCESS EXCLUSIVE True True

``statement_locks`` returns one result for each statement. ``rewrite`` is
``True`` when PostgreSQL writes a new copy of the table. ``scan`` is ``True``
when PostgreSQL reads every row while it holds the lock. Some answers depend
on the database, for example the old type in ``ALTER COLUMN TYPE``. Then the
value is ``None``, and ``notes`` tells what the answer depends on. A statement
without a rule has ``known`` set to ``False``.

Dependencies
------------

Find the relations, functions, and types that each statement uses:

.. code-block:: python

   tree = postgast.parse("CREATE VIEW s.v2 AS SELECT s.f(id)::s.money_t FROM s.v1")
   (result,) = postgast.statement_dependencies(tree)
   result.relations  # (ObjectRef(schema='s', name='v1'),)
   result.functions  # (ObjectRef(schema='s', name='f'),)
   result.types  # (ObjectRef(schema='s', name='money_t'),)

A migration tool can use the result to run each statement after the objects
that it uses. The result leaves out CTE names, built-in types, and the object
that the statement creates. The helper reads ``LANGUAGE sql`` function bodies.
It does not read PL/pgSQL bodies, and ``notes`` then says so.

Tree Walking
------------

Walk all nodes in a parse tree with depth-first traversal:

.. code-block:: python

   for field_name, node in postgast.walk(tree):
       print(type(node).__name__, field_name)

Or use the visitor pattern:

.. code-block:: python

   class TableCollector(postgast.Visitor):
       def __init__(self):
           self.tables = []

       def visit_RangeVar(self, node):
           self.tables.append(node.relname)

   collector = TableCollector()
   collector.visit(tree)
   print(collector.tables)

Rewriting a Tree
----------------

Subclass ``Transformer`` to change a tree in place. A ``visit_`` method can
change the node, return a new node, or return ``self.REMOVE``:

.. code-block:: python

   class AddSchema(postgast.Transformer):
       def visit_RangeVar(self, node):
           if not node.schemaname:
               node.schemaname = "app"

       def visit_ResTarget(self, node):
           if self.find_ancestor(postgast.pg_query_pb2.SelectStmt) and node.name == "secret":
               return self.REMOVE

   tree = AddSchema().transform(postgast.parse("SELECT id, 1 AS secret FROM users"))
   postgast.deparse(tree)  # 'SELECT id FROM app.users'

Return ``self.SKIP`` to keep a node and not visit its children. The
``ancestors`` property holds the path from the root to the node.

Typed Nodes
-----------

``postgast.wrap`` puts a typed wrapper from ``postgast.nodes`` around a
protobuf tree. Each field is a property. A ``Node`` field gives the wrapper of
the inner node:

.. code-block:: python

   from postgast.nodes import Alias, ColumnRef, ParseResult, RangeVar, RawStmt, ResTarget, SelectStmt, String

   tree = postgast.parse("SELECT * FROM users")
   stmt = postgast.wrap(tree).stmts[0].stmt
   stmt.from_clause[0].relname  # 'users'

Set a property to change the tree. The new value goes into the protobuf
message below the wrapper:

.. code-block:: python

   table = stmt.from_clause[0]
   table.relname = "accounts"
   table.alias = Alias(aliasname="a")
   stmt.target_list = [*stmt.target_list, ResTarget(val=ColumnRef(fields=[String(sval="id")]))]
   postgast.deparse(tree)  # 'SELECT *, id FROM accounts a'

Build a new tree from keyword arguments:

.. code-block:: python

   tree = ParseResult(stmts=[RawStmt(stmt=SelectStmt(
       target_list=[ResTarget(val=ColumnRef(fields=[String(sval="id")]))],
       from_clause=[RangeVar(relname="t", inh=True)],
   ))])
   postgast.deparse(tree)  # 'SELECT id FROM t'

Some rules apply to edits:

- A setter copies the value into the tree. Later changes to the wrapper that
  you assigned do not change the tree. Read the property again to get a
  wrapper on the copy.
- A list property returns a new list. ``append`` on that list does not change
  the tree. Assign a whole list instead.
- A setter checks the type of a node. A ``Node`` field takes any node. A field
  of one message type, such as ``RangeVar.alias``, takes only that type.
  Protobuf checks the type of a scalar value.
- The parser sets some fields that a new message does not have. For example,
  ``RangeVar(inh=True)`` is ``t``, but ``RangeVar()`` is ``ONLY t``.

``to_dict()`` returns the tree as plain ``dict`` and ``list`` values, for
tests and debug output:

.. code-block:: python

   RangeVar(relname="t", inh=True).to_dict()
   # {'_type': 'RangeVar', 'relname': 't', 'inh': True}

AST Helpers
-----------

Extract common information from parse trees:

.. code-block:: python

   tree = postgast.parse("SELECT u.id, u.name FROM users u JOIN orders o ON u.id = o.user_id")

   postgast.extract_tables(tree)    # ["users", "orders"]
   postgast.extract_columns(tree)   # ["u.id", "u.name", "u.id", "o.user_id"]
   postgast.extract_functions(tree) # []

Find specific node types:

.. code-block:: python

   from postgast.pg_query_pb2 import RangeVar

   for node in postgast.find_nodes(tree, RangeVar):
       print(node.relname, node.alias.aliasname if node.alias.aliasname else "")

DDL Helpers
-----------

Generate ``DROP`` statements from ``CREATE`` DDL:

.. code-block:: python

   postgast.to_drop("CREATE FUNCTION add(a int, b int) RETURNS int AS $$ SELECT a + b $$ LANGUAGE sql")
   # => "DROP FUNCTION add(int, int)"

Rewrite ``CREATE`` to ``CREATE OR REPLACE``:

.. code-block:: python

   postgast.ensure_or_replace("CREATE FUNCTION add(a int, b int) RETURNS int AS $$ SELECT a + b $$ LANGUAGE sql")
   # => "CREATE OR REPLACE FUNCTION ..."

Error Handling
--------------

All functions raise :class:`~postgast.PgQueryError` on invalid SQL:

.. code-block:: python

   try:
       postgast.parse("SELECT FROM")
   except postgast.PgQueryError as e:
       print(e.message)     # Error message
       print(e.cursorpos)   # 1-based character position in the SQL string

Positions
---------

libpg_query reports two kinds of position:

- ``PgQueryError.cursorpos`` is a 1-based **character** offset. Use it to index the Python ``str``.
- The ``location`` field of each parse tree node, ``stmt_location`` and ``stmt_len`` of a ``RawStmt``, and ``start``
  and ``end`` of a ``ScanToken`` are 0-based **byte** offsets into the UTF-8 encoding of the SQL text.

The two kinds differ when the SQL text holds a multibyte character. :class:`~postgast.OffsetMap` converts byte offsets
to string indexes. It reads the text one time, so many conversions for the same text are cheap:

.. code-block:: python

   sql = "SELECT 'ü', x FROM t"
   offsets = postgast.OffsetMap(sql)
   tree = postgast.parse(sql)
   target = tree.stmts[0].stmt.select_stmt.target_list[1].res_target
   print(target.location)                       # 13 (byte offset)
   print(offsets.char_index(target.location))   # 12 (string index)
   print(sql[offsets.char_index(target.location)])  # x
