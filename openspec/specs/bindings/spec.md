# bindings Specification

## Purpose

Low-level infrastructure for interfacing Python with libpg_query: ctypes bindings to load and call the C shared library,
generated protobuf Python module for AST types, and structured error handling to translate C errors into Python
exceptions.

______________________________________________________________________

## ctypes Interface

### Requirement: Platform-aware library resolution

The module SHALL resolve the correct shared library for the current platform using a two-step search:

1. First, look for a vendored copy adjacent to the `_native.py` module (`libpg_query.so` on Linux, `libpg_query.dylib`
   on macOS, `pg_query.dll` on Windows).
1. If no vendored copy is found, fall back to `ctypes.util.find_library("pg_query")` for system-installed libraries.

#### Scenario: Load vendored library on Linux

- **WHEN** the module is imported on a Linux system
- **AND** `libpg_query.so` exists in the package directory
- **THEN** it loads the vendored `libpg_query.so`

#### Scenario: Load vendored library on macOS

- **WHEN** the module is imported on a macOS system
- **AND** `libpg_query.dylib` exists in the package directory
- **THEN** it loads the vendored `libpg_query.dylib`

#### Scenario: Load vendored library on Windows

- **WHEN** the module is imported on a Windows system
- **AND** `pg_query.dll` exists in the package directory
- **THEN** it loads the vendored `pg_query.dll`

#### Scenario: Fall back to system library

- **WHEN** the module is imported on any platform
- **AND** no vendored library exists in the package directory
- **THEN** it falls back to `ctypes.util.find_library("pg_query")`

#### Scenario: Load on Linux without vendored copy

- **WHEN** the module is imported on a Linux system
- **AND** no vendored `libpg_query.so` exists in the package directory
- **AND** libpg_query is installed system-wide
- **THEN** it loads the system `libpg_query.so` via `ctypes.util.find_library`

### Requirement: Library load failure raises clear error

The module SHALL raise an OSError with a descriptive message if libpg_query cannot be found via either the vendored path
or the system library search.

#### Scenario: Library not installed

- **WHEN** no vendored library exists in the package directory
- **AND** libpg_query is not installed on the system
- **THEN** an OSError is raised with a message indicating the library was not found

### Requirement: Error struct binding

The module SHALL define a ctypes Structure for PgQueryError with fields: message, funcname, filename, lineno, cursorpos,
context.

#### Scenario: Error struct field access

- **WHEN** a C function returns a result with a non-null error pointer
- **THEN** the error's message, funcname, filename, lineno, cursorpos, and context fields are accessible as Python
  attributes

### Requirement: Split statement struct binding

The module SHALL define a `PgQuerySplitStmt` ctypes Structure with fields `stmt_location` (`c_int`) and `stmt_len`
(`c_int`), matching the C `PgQuerySplitStmt` struct from `pg_query.h`.

#### Scenario: Struct fields match C layout

- **WHEN** a `PgQuerySplitStmt` instance is populated from a C function result
- **THEN** `stmt_location` contains the byte offset of the statement start and `stmt_len` contains the byte length of
  the statement

### Requirement: Result struct bindings

The module SHALL define ctypes Structures for all libpg_query result types: PgQueryParseResult,
PgQueryProtobufParseResult, PgQueryNormalizeResult, PgQueryFingerprintResult, PgQueryScanResult, PgQuerySplitResult,
PgQueryDeparseResult, PgQueryPlpgsqlParseResult. The `PgQuerySplitResult.stmts` field SHALL be typed as
`POINTER(POINTER(PgQuerySplitStmt))` to match the C struct layout where `stmts` is `PgQuerySplitStmt **`. The
`PgQueryPlpgsqlParseResult` struct SHALL have fields `plpgsql_funcs` (`c_char_p`) and `error` (`POINTER(PgQueryError)`).

#### Scenario: Result structs match C layout

- **WHEN** a ctypes result struct is populated by a C function call
- **THEN** its fields correspond to the C struct layout and values are correctly marshalled

#### Scenario: Split result stmts field type

- **WHEN** `PgQuerySplitResult` is used with `pg_query_split_with_scanner`
- **THEN** `stmts[i].contents` yields a `PgQuerySplitStmt` with accessible `stmt_location` and `stmt_len` attributes

### Requirement: Core function signatures declared

The module SHALL set argtypes and restype on all public libpg_query functions: pg_query_parse, pg_query_parse_protobuf,
pg_query_normalize, pg_query_fingerprint, pg_query_scan, pg_query_split_with_scanner, pg_query_deparse_protobuf,
pg_query_parse_plpgsql, and their corresponding pg_query_free\_\* functions.

#### Scenario: Parse function signature

- **WHEN** pg_query_parse is called via ctypes with a bytes argument
- **THEN** it returns a PgQueryParseResult struct

#### Scenario: Free function signature

- **WHEN** a pg_query_free\_\* function is called with its corresponding result struct
- **THEN** it completes without error and the result memory is released

______________________________________________________________________

## Protobuf Bindings

### Requirement: Generated protobuf module

The package SHALL provide a `pg_query_pb2` module. At import time, the module builds its message classes from the
committed serialized descriptor set. It uses the public `descriptor_pool`, `descriptor_pb2`, and `message_factory` APIs.
For enum wrappers, it uses `google.protobuf.internal.enum_type_wrapper`. protoc gencode imports the same module. The
module SHALL NOT be protoc gencode. It SHALL NOT call `google.protobuf.runtime_version.ValidateProtobufRuntimeVersion`,
so no gencode/runtime version gate applies to it.

The module SHALL expose these names at module level:

- every top-level message as a class
- every top-level enum as an `EnumTypeWrapper`
- every top-level enum value as an integer constant
- the file descriptor as `DESCRIPTOR`
- the pool as `DESCRIPTOR_POOL`

These names SHALL match the names that `protoc --python_out` publishes for the same schema. `pg_query_pb2.pyi` then
stays an accurate stub.

#### Scenario: Module is importable

- **WHEN** the package is installed
- **THEN** `from postgast.pg_query_pb2 import ParseResult` succeeds without error

#### Scenario: ParseResult message structure

- **WHEN** the `ParseResult` message is inspected
- **THEN** it has an `int32 version` field and a `repeated RawStmt stmts` field matching the proto schema

#### Scenario: Imports on a protobuf runtime newer than the generating protoc

- **WHEN** the protobuf runtime has a newer major version than the protoc release that wrote `pg_query.desc`
- **AND** a user imports the module
- **THEN** the import succeeds with no error and no version warning

#### Scenario: Imports on the declared minimum protobuf runtime

- **WHEN** a user imports the module on the lowest installable protobuf version that `dependencies` permits
- **THEN** the import succeeds and message classes are usable

#### Scenario: Top-level enum values are module constants

- **WHEN** user code reads `pg_query_pb2.AEXPR_OP`, `pg_query_pb2.SORTBY_ASC`, or `pg_query_pb2.AT_AddColumn`
- **THEN** each resolves to the integer value declared for it in the proto schema

#### Scenario: Enum wrappers behave as protoc enums

- **WHEN** user code calls `pg_query_pb2.A_Expr_Kind.Name(pg_query_pb2.AEXPR_OP)`
- **THEN** it returns `"AEXPR_OP"`, and `.Value("AEXPR_OP")` returns the same integer

#### Scenario: Nested types are reachable on their parent class

- **WHEN** user code accesses `pg_query_pb2.SummaryResult.Table` or `pg_query_pb2.SummaryResult.Context`
- **THEN** the nested message class and nested enum are available as attributes of the parent class

#### Scenario: Every descriptor entry is published

- **WHEN** the file descriptor is walked for top-level messages, top-level enums, and enum value names
- **THEN** a module attribute exists for each one

### Requirement: Protobuf runtime dependency

The package SHALL declare `protobuf>=5.29` as a runtime dependency in `pyproject.toml` `dependencies`. The declaration
SHALL have no upper version bound. `protobuf` is the official Google protobuf library. The declared floor SHALL be a
version that can import `pg_query_pb2`.

#### Scenario: Dependency is installed automatically

- **WHEN** a user runs `pip install postgast`
- **THEN** the `protobuf` package is installed as a dependency

#### Scenario: Declared floor is importable

- **WHEN** the lowest protobuf version permitted by `dependencies` is installed
- **THEN** `import postgast` succeeds

#### Scenario: No upper bound blocks new majors

- **WHEN** a protobuf release with a newer major version than the one used during development is installed
- **THEN** the dependency declaration permits it and `import postgast` succeeds

### Requirement: Makefile regeneration target

The project SHALL provide a `make proto` target that regenerates the committed descriptor set and type stub from the
vendored proto file, invoking protoc with `--descriptor_set_out`, `--include_imports`, and `--pyi_out`. The target SHALL
NOT use `--python_out`, because `pg_query_pb2.py` is hand-written source rather than generated output. Maintainers use
this target when they update the vendored `pg_query.proto`.

#### Scenario: Regeneration produces identical output

- **WHEN** `make proto` is run without modifying the vendored proto file
- **THEN** the generated `pg_query.desc` and `pg_query_pb2.pyi` are byte-identical to the committed versions

#### Scenario: Regeneration reflects proto changes

- **WHEN** the vendored `pg_query.proto` is updated and `make proto` is run
- **THEN** `pg_query.desc` and `pg_query_pb2.pyi` reflect the updated proto definitions

#### Scenario: Loader is not overwritten

- **WHEN** `make proto` is run
- **THEN** `src/postgast/pg_query_pb2.py` is left untouched

### Requirement: Protobuf module re-export

The generated protobuf module SHALL be re-exported from the `postgast` package as `postgast.pg_query_pb2` so users can
access AST node types (e.g., `from postgast.pg_query_pb2 import ParseResult, Node, SelectStmt`).

#### Scenario: Public re-export access

- **WHEN** user code runs `from postgast import pg_query_pb2`
- **THEN** the module is accessible and contains protobuf message classes

### Requirement: Committed descriptor set

The package SHALL include a serialized `FileDescriptorSet` at `src/postgast/pg_query.desc`. protoc writes the file from
the vendored `vendor/libpg_query/protobuf/pg_query.proto` with `--include_imports`. The repository SHALL hold the file.
The wheel and the sdist SHALL both ship it as package data, so users who install from either do not need `protoc`.

#### Scenario: Descriptor ships in the installed package

- **WHEN** the package is installed from a wheel or an sdist
- **THEN** `pg_query.desc` is next to the `postgast` package modules
- **AND** `importlib.resources` can read it

#### Scenario: Descriptor set is self-contained

- **WHEN** a tool parses the descriptor set
- **THEN** the set holds every file that it references
- **AND** each file comes after the files that it depends on

#### Scenario: Descriptor matches the vendored schema

- **WHEN** a maintainer compares the committed descriptor set with the vendored `pg_query.proto`
- **THEN** the message and field definitions match
- **AND** parse results from the native library deserialize correctly

### Requirement: Isolated descriptor pool

The `pg_query_pb2` module SHALL register its descriptors in a private `DescriptorPool`, not in the default pool. It
SHALL expose that pool as `pg_query_pb2.DESCRIPTOR_POOL`. An import of postgast SHALL NOT add `pg_query.proto` to the
default descriptor pool. postgast can then coexist with any other package that registers the same schema.

#### Scenario: Default pool is left untouched

- **WHEN** `postgast` is imported
- **THEN** `descriptor_pool.Default()` does not contain a file named `pg_query.proto`

#### Scenario: Coexists with another registration of the same schema

- **WHEN** another module registers its own `pg_query.proto` in the default pool in the same process
- **THEN** importing postgast succeeds without a duplicate-file conflict

#### Scenario: Pool is reachable for advanced callers

- **WHEN** user code needs descriptor lookup by fully-qualified name
- **THEN** `pg_query_pb2.DESCRIPTOR_POOL.FindMessageTypeByName("pg_query.Node")` resolves

#### Scenario: Wire compatibility across pools

- **WHEN** a message built from postgast's pool is serialized and parsed by a class built from a different pool for the
  same schema
- **THEN** the field values round-trip identically

______________________________________________________________________

## Error Handling

### Requirement: PgQueryError exception class

The module SHALL provide a `PgQueryError` exception class that inherits from `Exception` and exposes structured fields
from the C `PgQueryError` struct: `message` (str), `cursorpos` (int), `context` (str | None), `funcname` (str | None),
`filename` (str | None), `lineno` (int).

#### Scenario: Exception has structured attributes

- **WHEN** a `PgQueryError` is raised due to invalid SQL
- **THEN** the exception's `message` attribute contains the error description, `cursorpos` contains the 1-based position
  in the SQL string where the error was detected, and `str(exception)` returns the message

#### Scenario: Exception is catchable

- **WHEN** user code wraps a postgast call in `try/except PgQueryError`
- **THEN** the exception is caught and its structured fields are accessible

#### Scenario: Optional fields are None when absent

- **WHEN** the C error struct has NULL values for context, funcname, or filename
- **THEN** the corresponding Python attributes SHALL be `None`

### Requirement: Error checking helper

The module SHALL provide an internal helper that inspects a C result struct's error pointer. If the error pointer is
non-null, the helper SHALL extract the error fields and raise `PgQueryError`. The caller is responsible for freeing the
C result (typically via a `finally` block).

#### Scenario: Non-null error pointer raises exception

- **WHEN** a C function returns a result with a non-null error pointer
- **THEN** the helper raises `PgQueryError` with the error fields populated

#### Scenario: Null error pointer does not raise

- **WHEN** a C function returns a result with a null error pointer
- **THEN** the helper returns without raising and the result remains available for value extraction
