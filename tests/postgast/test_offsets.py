from __future__ import annotations

import pytest

from postgast import OffsetMap, PgQueryError, char_index, parse, scan, split


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "",
        "SELECT 'ü', x FROM t",
        "SELECT '日本語' AS \"名前\", y",
        "SELECT '🐘🐘' || z",
    ],
)
def test_round_trip_for_every_character(sql: str) -> None:
    offsets = OffsetMap(sql)
    encoded = sql.encode("utf-8")
    for index in range(len(sql) + 1):
        byte = offsets.byte_offset(index)
        assert byte == len(sql[:index].encode("utf-8"))
        assert offsets.char_index(byte) == index
    assert offsets.byte_offset(len(sql)) == len(encoded)


def test_offset_inside_multibyte_character() -> None:
    sql = "a🐘b"
    offsets = OffsetMap(sql)
    assert [offsets.char_index(b) for b in range(7)] == [0, 1, 1, 1, 1, 2, 3]


def test_offset_after_end() -> None:
    offsets = OffsetMap("SELECT 'ü'")
    assert offsets.char_index(1000) == len("SELECT 'ü'")
    assert offsets.byte_offset(1000) == len("SELECT 'ü'".encode())


def test_negative_offsets_raise() -> None:
    offsets = OffsetMap("SELECT 1")
    with pytest.raises(ValueError, match="negative"):
        offsets.char_index(-1)
    with pytest.raises(ValueError, match="negative"):
        offsets.byte_offset(-1)


def test_char_index_function() -> None:
    assert char_index("SELECT 'ü' x", 12) == 11
    assert char_index("SELECT 1", 7) == 7


def test_node_location() -> None:
    sql = "SELECT '日本', col FROM t"
    offsets = OffsetMap(sql)
    target = parse(sql).stmts[0].stmt.select_stmt.target_list[1].res_target
    assert target.location != sql.index("col")
    assert offsets.char_index(target.location) == sql.index("col")


def test_scan_tokens() -> None:
    sql = "SELECT 'ü', \"名\" FROM t"
    offsets = OffsetMap(sql)
    texts = [sql[offsets.char_slice(token.start, token.end)] for token in scan(sql).tokens]
    assert texts == ["SELECT", "'ü'", ",", '"名"', "FROM", "t"]


def test_stmt_location() -> None:
    sql = "SELECT 'ü'; SELECT '日本'; SELECT 3"
    offsets = OffsetMap(sql)
    stmts = parse(sql).stmts
    middle = stmts[1]
    start = offsets.char_index(middle.stmt_location)
    end = offsets.char_index(middle.stmt_location + middle.stmt_len)
    assert sql[start:end].strip() == split(sql)[1]
    assert sql[offsets.char_index(stmts[2].stmt_location) :].strip() == split(sql)[2]


@pytest.mark.parametrize(
    ("sql", "token"),
    [
        ("SELECT 'ü' FROM WHERE", "WHERE"),
        ("SELECT 'üüüü', 1 2", "2"),
        ("SELECT '🐘' || 'unterminated", "'unterminated"),
    ],
)
def test_cursorpos_counts_characters(sql: str, token: str) -> None:
    with pytest.raises(PgQueryError) as exc_info:
        parse(sql)
    assert exc_info.value.cursorpos == sql.index(token) + 1


def test_scan_cursorpos_counts_characters() -> None:
    sql = "SELECT 'ü', 'abc"
    with pytest.raises(PgQueryError) as exc_info:
        scan(sql)
    assert exc_info.value.cursorpos == sql.index("'abc") + 1
