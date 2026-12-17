"""Tests for the keyword sets and quote_ident."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Final

import pytest

import postgast.pg_query_pb2 as pb
from postgast import (
    ALL_KEYWORDS,
    COL_NAME_KEYWORDS,
    RESERVED_KEYWORDS,
    TYPE_FUNC_NAME_KEYWORDS,
    UNRESERVED_KEYWORDS,
    parse,
    quote_ident,
    scan,
)

_ROOT: Final = Path(__file__).parents[2]

_CATEGORIES: Final = (
    (UNRESERVED_KEYWORDS, pb.UNRESERVED_KEYWORD),
    (COL_NAME_KEYWORDS, pb.COL_NAME_KEYWORD),
    (TYPE_FUNC_NAME_KEYWORDS, pb.TYPE_FUNC_NAME_KEYWORD),
    (RESERVED_KEYWORDS, pb.RESERVED_KEYWORD),
)


class TestKeywordSets:
    def test_sets_do_not_overlap(self) -> None:
        total = sum(len(words) for words, _ in _CATEGORIES)
        assert total == len(ALL_KEYWORDS)

    def test_each_keyword_matches_scan(self) -> None:
        for words, kind in _CATEGORIES:
            for word in sorted(words):
                tokens = list(scan(word).tokens)
                assert len(tokens) == 1, word
                assert tokens[0].keyword_kind == kind, word

    @pytest.mark.parametrize("word", ["orders", "id", "foo_bar"])
    def test_plain_words_are_not_keywords(self, word: str) -> None:
        assert word not in ALL_KEYWORDS
        assert next(iter(scan(word).tokens)).keyword_kind == pb.NO_KEYWORD

    def test_known_members(self) -> None:
        assert "select" in RESERVED_KEYWORDS
        assert "left" in TYPE_FUNC_NAME_KEYWORDS
        assert "int" in COL_NAME_KEYWORDS
        assert "name" in UNRESERVED_KEYWORDS

    def test_generated_module_is_current(self) -> None:
        kwlist = _ROOT / "vendor" / "libpg_query" / "src" / "postgres" / "include" / "parser" / "kwlist.h"
        if not kwlist.is_file():
            pytest.skip("vendor/libpg_query is not checked out")
        spec = importlib.util.spec_from_file_location("generate_keywords", _ROOT / "scripts" / "generate_keywords.py")
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        entries = module._ENTRY.findall(kwlist.read_text(encoding="utf-8"))
        expected = module.render(entries)
        actual = (_ROOT / "src" / "postgast" / "keywords.py").read_text(encoding="utf-8")
        assert actual == expected, "Run 'make generate-keywords' and commit the result."


class TestQuoteIdent:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("orders", "orders"),
            ("_tmp1", "_tmp1"),
            ("name", "name"),
            ("Orders", '"Orders"'),
            ("1st", '"1st"'),
            ("order id", '"order id"'),
            ("a$b", '"a$b"'),
            ("ü", '"ü"'),
            ("", '""'),
            ('a"b', '"a""b"'),
            ("select", '"select"'),
            ("left", '"left"'),
            ("int", '"int"'),
        ],
    )
    def test_quote_ident(self, name: str, expected: str) -> None:
        assert quote_ident(name) == expected

    @pytest.mark.parametrize("name", ["Orders", "order id", 'a"b', "ü", "x$"])
    def test_round_trip_through_parser(self, name: str) -> None:
        tree = parse(f"SELECT {quote_ident(name)} FROM t")
        ref = tree.stmts[0].stmt.select_stmt.target_list[0].res_target.val.column_ref
        assert ref.fields[0].string.sval == name

    def test_every_keyword_is_valid_in_each_name_position(self) -> None:
        for word in sorted(ALL_KEYWORDS):
            q = quote_ident(word)
            sql = f"CREATE TABLE {q}.{q} ({q} {q}.{q}); SELECT {q}.{q}({q}) AS {q} FROM {q} {q}"
            tree = parse(sql)
            create = tree.stmts[0].stmt.create_stmt
            assert create.relation.relname == word
            assert create.table_elts[0].column_def.colname == word
