"""Bounded, strict CSV for positional records of UTF-8 text fields."""

import re

MODULE = "thirst::csv"
MAX_BYTES = 1_048_576
MAX_ROWS = 16_384
MAX_COLUMNS = 256
MAX_CELLS = 65_536
_UNQUOTED_FIELD = re.compile(r'[^,"\r\n]*')


def _text_size(value: object) -> int:
    if type(value) is not str:
        raise TypeError("CSV requires text fields")
    if len(value) > MAX_BYTES:
        raise ValueError("CSV exceeds the UTF-8 byte limit")
    if "\x00" in value:
        raise ValueError("CSV text contains NUL")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ValueError("CSV contains an invalid Unicode scalar") from error
    if size > MAX_BYTES:
        raise ValueError("CSV exceeds the UTF-8 byte limit")
    return size


def _quoted_field(text: str, start: int) -> tuple[str, int]:
    pieces = []
    while True:
        quote = text.find('"', start)
        if quote < 0:
            raise ValueError("CSV has an unterminated quoted field")
        if quote + 1 == len(text) or text[quote + 1] != '"':
            pieces.append(text[start:quote])
            return '"'.join(pieces), quote + 1
        pieces.append(text[start:quote])
        start = quote + 2


def parse(text: str) -> list[list[str]]:
    """Decode comma-separated records, preserving field text and row width."""
    _text_size(text)
    rows: list[list[str]] = []
    offset = 1 if text.startswith("\ufeff") else 0
    cells = 0
    while offset < len(text):
        if len(rows) == MAX_ROWS:
            raise ValueError("CSV exceeds the row limit")
        row: list[str] = []
        while True:
            if len(row) == MAX_COLUMNS or cells == MAX_CELLS:
                raise ValueError("CSV exceeds the column or cell limit")
            if offset < len(text) and text[offset] == '"':
                value, offset = _quoted_field(text, offset + 1)
            else:
                match = _UNQUOTED_FIELD.match(text, offset)
                assert match is not None  # The pattern includes the empty field.
                value, offset = match.group(), match.end()
            row.append(value)
            cells += 1
            if offset == len(text):
                break
            separator = text[offset]
            offset += 1
            if separator == ",":
                continue
            if separator == "\r":
                if offset == len(text) or text[offset] != "\n":
                    raise ValueError("CSV requires LF or CRLF between records")
                offset += 1
            elif separator != "\n":
                raise ValueError("CSV has an unexpected quote or data after a quote")
            break
        rows.append(row)
    return rows


def stringify(rows: object) -> str:
    """Encode text rows with CRLF record terminators and deterministic quoting."""
    if type(rows) is not list:
        raise TypeError("CSV requires a list of records")
    if len(rows) > MAX_ROWS:
        raise ValueError("CSV exceeds the row limit")
    records = []
    total_bytes = cells = 0
    for row in rows:
        if type(row) is not list or not row:
            raise TypeError("CSV requires a nonempty list of fields for each record")
        cells += len(row)
        if len(row) > MAX_COLUMNS or cells > MAX_CELLS:
            raise ValueError("CSV exceeds the column or cell limit")
        fields = []
        total_bytes += len(row) + 1  # Commas and CRLF.
        for value in row:
            total_bytes += _text_size(value)
            quote = (
                (not value and len(row) == 1)
                or value.startswith("\ufeff")
                or any(character in value for character in ',"\r\n')
            )
            if quote:
                total_bytes += 2 + value.count('"')
            if total_bytes > MAX_BYTES:
                raise ValueError("CSV exceeds the UTF-8 byte limit")
            fields.append('"' + value.replace('"', '""') + '"' if quote else value)
        records.append(",".join(fields) + "\r\n")
    return "".join(records)
