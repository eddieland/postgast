"""Conversion between UTF-8 byte offsets and Python string indexes.

libpg_query reports positions as offsets into the UTF-8 encoding of the SQL text. These positions include
``PgQueryError.cursorpos``, the ``location`` field of each parse tree node, ``stmt_location`` in a ``RawStmt``, and the
``start`` and ``end`` of each ``ScanToken``. A Python ``str`` uses character indexes. The two values differ when the text
holds a multibyte character.
"""

from __future__ import annotations

from bisect import bisect_right


class OffsetMap:
    """Convert UTF-8 byte offsets in one SQL text to character indexes, and back.

    The constructor reads the text one time. Each conversion after that is a binary search, so many conversions for the
    same text are cheap. For ASCII text, both conversions return the input value.

    A byte offset that points inside a multibyte character converts to the index of that character. A byte offset
    after the end of the text converts to ``len(sql)``. A negative offset raises ``ValueError``.

    Example:
        >>> from postgast import OffsetMap, scan
        >>> sql = "SELECT 'ü', x"
        >>> offsets = OffsetMap(sql)
        >>> token = scan(sql).tokens[-1]
        >>> token.start, offsets.char_index(token.start)
        (13, 12)
        >>> sql[offsets.char_index(token.start) : offsets.char_index(token.end)]
        'x'
    """

    __slots__ = ("_byte_len", "_char_len", "_starts")

    def __init__(self, sql: str) -> None:
        """Build the offset table for *sql*.

        Args:
            sql: The SQL text that the byte offsets refer to.
        """
        self._char_len = len(sql)
        self._byte_len = len(sql.encode("utf-8"))
        starts: list[int] | None = None
        if self._byte_len != self._char_len:
            starts = []
            position = 0
            for char in sql:
                starts.append(position)
                position += len(char.encode("utf-8", "surrogatepass"))
        self._starts = starts

    def char_index(self, byte_offset: int) -> int:
        """Return the character index for a 0-based UTF-8 byte offset.

        Args:
            byte_offset: A 0-based offset into the UTF-8 encoding of the text.

        Returns:
            The 0-based index of the character that holds the byte. The value is ``len(sql)`` for an offset at or after
            the end of the text.

        Raises:
            ValueError: If *byte_offset* is negative.
        """
        if byte_offset < 0:
            raise ValueError(f"byte offset must not be negative, got {byte_offset}")
        if byte_offset >= self._byte_len:
            return self._char_len
        if self._starts is None:
            return byte_offset
        return bisect_right(self._starts, byte_offset) - 1

    def byte_offset(self, char_index: int) -> int:
        """Return the 0-based UTF-8 byte offset of a character index.

        Args:
            char_index: A 0-based character index into the text.

        Returns:
            The byte offset where the character starts. The value is the byte length of the text for an index at or
            after the end of the text.

        Raises:
            ValueError: If *char_index* is negative.
        """
        if char_index < 0:
            raise ValueError(f"character index must not be negative, got {char_index}")
        if char_index >= self._char_len:
            return self._byte_len
        if self._starts is None:
            return char_index
        return self._starts[char_index]

    def char_slice(self, byte_start: int, byte_end: int) -> slice:
        """Return a ``slice`` of the text for a range of UTF-8 byte offsets.

        Args:
            byte_start: The 0-based byte offset where the range starts.
            byte_end: The 0-based byte offset where the range ends (exclusive).

        Returns:
            A ``slice`` with character indexes, so that ``sql[result]`` returns the text of the range.
        """
        return slice(self.char_index(byte_start), self.char_index(byte_end))


def char_index(sql: str, byte_offset: int) -> int:
    """Return the character index in *sql* for a 0-based UTF-8 byte offset.

    This function builds an :class:`OffsetMap` for each call. Use :class:`OffsetMap` to convert many offsets for the same
    text.

    Args:
        sql: The SQL text that the byte offset refers to.
        byte_offset: A 0-based offset into the UTF-8 encoding of *sql*.

    Returns:
        The 0-based index of the character that holds the byte.

    Raises:
        ValueError: If *byte_offset* is negative.

    Example:
        >>> char_index("SELECT 'ü' x", 12)
        11
    """
    return OffsetMap(sql).char_index(byte_offset)
