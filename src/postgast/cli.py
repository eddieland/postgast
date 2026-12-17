"""Command line interface for postgast.

Run ``postgast --help`` or ``python -m postgast --help`` for the list of commands. Each command reads SQL from a file,
or from standard input when the file is ``-`` or not given.

Exit status:

- ``0``: the command succeeded.
- ``1``: the SQL has a syntax error. The message names the file, the line, and the column.
- ``2``: the command line is not correct, or the file cannot be read.
"""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING, Final

from google.protobuf.json_format import MessageToJson

from postgast.deparse import deparse
from postgast.errors import PgQueryError
from postgast.fingerprint import fingerprint
from postgast.normalize import normalize
from postgast.parse import parse
from postgast.split import split
from postgast.version import PG_VERSION, __version__

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

#: Exit status for a SQL syntax error.
EXIT_SQL_ERROR: Final = 1

#: Exit status for a command line error or a file that cannot be read. ``argparse`` uses the same value.
EXIT_USAGE_ERROR: Final = 2

#: Name in error messages for SQL that comes from standard input.
_STDIN_NAME: Final = "<stdin>"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``postgast`` command.

    Args:
        argv: The command line arguments without the program name. ``None`` means ``sys.argv[1:]``.

    Returns:
        The exit status: ``0`` for success, ``1`` for a SQL syntax error, ``2`` for a file that cannot be read.
    """
    args = _parser().parse_args(argv)
    command: Callable[[argparse.Namespace, str], str] = args.command
    path: str = args.file
    name = _STDIN_NAME if path == "-" else path
    try:
        sql = _read(path)
    except OSError as e:
        sys.stderr.write(f"postgast: {name}: {e.strerror or e}\n")
        return EXIT_USAGE_ERROR
    try:
        output = command(args, sql)
    except PgQueryError as e:
        sys.stderr.write(_error_message(name, sql, e) + "\n")
        return EXIT_SQL_ERROR
    sys.stdout.write(output)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="postgast",
        description="Parse, format, normalize, fingerprint, and split PostgreSQL SQL.",
    )
    parser.add_argument(
        "--version", action="version", version=f"postgast {__version__} (PostgreSQL parser {PG_VERSION})"
    )
    commands = parser.add_subparsers(title="commands", required=True, metavar="COMMAND")

    format_parser = _add_command(
        commands, "format", _format, "Pretty-print SQL with the libpg_query pretty printer. Keeps comments."
    )
    format_parser.add_argument("--indent", type=int, default=4, help="spaces per indent level (default: 4)")
    format_parser.add_argument(
        "--max-line-length", type=int, default=80, help="target maximum line length (default: 80)"
    )
    format_parser.add_argument("--commas-first", action="store_true", help="put commas at the start of lines in lists")

    normalize_parser = _add_command(commands, "normalize", _normalize, "Replace constants with $1, $2, ... parameters.")
    normalize_parser.add_argument(
        "--utility-only",
        action="store_true",
        help="replace only the constants that can hold a secret in utility statements",
    )

    _add_command(commands, "fingerprint", _fingerprint, "Print the fingerprint of the SQL as hexadecimal.")
    _add_command(commands, "parse", _parse, "Print the parse tree as JSON.")

    split_parser = _add_command(commands, "split", _split, "Print each statement as one record.")
    split_parser.add_argument(
        "-0",
        "--null",
        action="store_true",
        help="end each statement with a NUL character instead of a newline (for xargs -0)",
    )
    split_parser.add_argument(
        "--method",
        choices=("parser", "scanner"),
        default="parser",
        help="split with the parser (default) or with the scanner, which accepts invalid statements",
    )
    return parser


def _add_command(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],  # pyright: ignore[reportPrivateUsage]
    name: str,
    function: Callable[[argparse.Namespace, str], str],
    description: str,
) -> argparse.ArgumentParser:
    command = commands.add_parser(name, help=description, description=description)
    command.add_argument("file", nargs="?", default="-", help="SQL file to read (default: standard input)")
    command.set_defaults(command=function)
    return command


def _format(args: argparse.Namespace, sql: str) -> str:
    return deparse(
        parse(sql),
        pretty_print=True,
        comments_from=sql,
        indent_size=args.indent,
        max_line_length=args.max_line_length,
        commas_start_of_line=args.commas_first,
        trailing_newline=True,
    )


def _normalize(args: argparse.Namespace, sql: str) -> str:
    return normalize(sql, utility_only=args.utility_only) + "\n"


def _fingerprint(_args: argparse.Namespace, sql: str) -> str:
    return fingerprint(sql).hex + "\n"


def _parse(_args: argparse.Namespace, sql: str) -> str:
    return MessageToJson(parse(sql), indent=2) + "\n"


def _split(args: argparse.Namespace, sql: str) -> str:
    end = "\0" if args.null else "\n"
    return "".join(statement + end for statement in split(sql, method=args.method))


def _read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as stream:
        return stream.read()


def _error_message(name: str, sql: str, error: PgQueryError) -> str:
    """Return a ``file:line:column: error: message`` text. Editors and CI tools read this form.

    Args:
        name: The file name, or ``<stdin>``.
        sql: The SQL text that the command read.
        error: The error from libpg_query.

    Returns:
        The message. It leaves out the line and the column when libpg_query gives no position.
    """
    if error.cursorpos <= 0:
        return f"{name}: error: {error.message}"
    index = min(error.cursorpos - 1, len(sql))
    line = sql.count("\n", 0, index) + 1
    column = index - (sql.rfind("\n", 0, index) + 1) + 1
    return f"{name}:{line}:{column}: error: {error.message}"


def run() -> None:
    """Run :func:`main` with ``sys.argv`` and exit with its status. The ``postgast`` console script calls this function."""
    sys.exit(main())
