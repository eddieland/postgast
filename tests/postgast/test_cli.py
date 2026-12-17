"""Tests for the postgast command line interface."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from typing import TYPE_CHECKING, Final

import pytest

from postgast import PG_VERSION, fingerprint, format_sql, parse
from postgast.cli import EXIT_SQL_ERROR, EXIT_USAGE_ERROR, main

if TYPE_CHECKING:
    from pathlib import Path

_SQL: Final = "select a, b from t -- keep me\nwhere x = 1;\ninsert into t values (2)"


@pytest.fixture
def sql_file(tmp_path: Path) -> Path:
    path = tmp_path / "query.sql"
    path.write_text(_SQL, encoding="utf-8")
    return path


def _stdin(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))


class TestFormat:
    def test_file(self, sql_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["format", str(sql_file)]) == 0
        out = capsys.readouterr().out
        assert out == format_sql(_SQL) + "\n"
        assert "-- keep me" in out

    def test_stdin(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        _stdin(monkeypatch, _SQL)
        assert main(["format"]) == 0
        from_stdin = capsys.readouterr().out
        _stdin(monkeypatch, _SQL)
        assert main(["format", "-"]) == 0
        assert capsys.readouterr().out == from_stdin
        assert from_stdin.startswith("SELECT a, b\nFROM t\n")

    def test_options(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        sql = "select aaaa, bbbb, cccc from t"
        _stdin(monkeypatch, sql)
        assert main(["format", "--indent", "2", "--max-line-length", "10", "--commas-first"]) == 0
        expected = format_sql(sql, indent_size=2, max_line_length=10, commas_start_of_line=True) + "\n"
        assert capsys.readouterr().out == expected


class TestOtherCommands:
    def test_normalize(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        _stdin(monkeypatch, "SELECT * FROM t WHERE id = 42")
        assert main(["normalize"]) == 0
        assert capsys.readouterr().out == "SELECT * FROM t WHERE id = $1\n"

    def test_normalize_utility_only(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        _stdin(monkeypatch, "ALTER ROLE app PASSWORD 'secret'; SELECT 1")
        assert main(["normalize", "--utility-only"]) == 0
        assert capsys.readouterr().out == "ALTER ROLE app PASSWORD $1; SELECT 1\n"

    def test_fingerprint(self, sql_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["fingerprint", str(sql_file)]) == 0
        assert capsys.readouterr().out == fingerprint(_SQL).hex + "\n"

    def test_parse(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        _stdin(monkeypatch, "SELECT 1")
        assert main(["parse"]) == 0
        tree = json.loads(capsys.readouterr().out)
        assert tree["version"] == parse("").version
        assert "SelectStmt" in tree["stmts"][0]["stmt"]

    def test_split(self, sql_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["split", str(sql_file)]) == 0
        assert capsys.readouterr().out == "select a, b from t -- keep me\nwhere x = 1\ninsert into t values (2)\n"

    def test_split_null(self, sql_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["split", "-0", str(sql_file)]) == 0
        records = capsys.readouterr().out.split("\0")
        assert records == ["select a, b from t -- keep me\nwhere x = 1", "insert into t values (2)", ""]

    def test_split_scanner_accepts_invalid_sql(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _stdin(monkeypatch, "SELECT FROM WHERE; SELECT 1")
        assert main(["split", "--method", "scanner"]) == 0
        assert capsys.readouterr().out == "SELECT FROM WHERE\n SELECT 1\n"


class TestErrors:
    def test_syntax_error_gives_line_and_column(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _stdin(monkeypatch, "SELECT 1;\nSELECT 'ü' FROM WHERE")
        assert main(["format"]) == EXIT_SQL_ERROR
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == '<stdin>:2:17: error: syntax error at or near "WHERE"\n'

    def test_syntax_error_names_the_file(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        path = tmp_path / "bad.sql"
        path.write_text("SELECT FROM WHERE", encoding="utf-8")
        assert main(["fingerprint", str(path)]) == EXIT_SQL_ERROR
        assert capsys.readouterr().err == f'{path}:1:13: error: syntax error at or near "WHERE"\n'

    def test_error_at_end_of_input(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        _stdin(monkeypatch, "SELECT (\n")
        assert main(["parse"]) == EXIT_SQL_ERROR
        assert capsys.readouterr().err == "<stdin>:2:1: error: syntax error at end of input\n"

    def test_missing_file(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        missing = tmp_path / "missing.sql"
        assert main(["format", str(missing)]) == EXIT_USAGE_ERROR
        assert capsys.readouterr().err == f"postgast: {missing}: No such file or directory\n"

    def test_unknown_command(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["nope"])
        assert exc_info.value.code == EXIT_USAGE_ERROR
        assert "invalid choice" in capsys.readouterr().err

    def test_no_command(self) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main([])
        assert exc_info.value.code == EXIT_USAGE_ERROR


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert f"PostgreSQL parser {PG_VERSION}" in capsys.readouterr().out


def test_python_dash_m() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "postgast", "fingerprint"],
        input="SELECT 1",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == fingerprint("SELECT 1").hex + "\n"


def test_format_separates_statements(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _stdin(monkeypatch, "select 1; select 2")
    assert main(["format"]) == 0
    assert capsys.readouterr().out == "SELECT 1;\n\nSELECT 2;\n"
