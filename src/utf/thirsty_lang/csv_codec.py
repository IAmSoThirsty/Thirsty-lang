"""Bounded, strict CSV for positional records of UTF-8 text fields."""

import re
from collections.abc import Iterator

from utf.thirsty_lang.execution import charge_sequence_result, checkpoint_execution
from utf.thirsty_lang.text_tools import utf16_units

MODULE = "thirst::csv"
MAX_BYTES = 1_048_576
MAX_ROWS = 16_384
MAX_COLUMNS = 256
MAX_CELLS = 65_536
MAX_RESULT_UNITS = MAX_BYTES + MAX_ROWS + MAX_CELLS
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
    for _ in range(0, len(value), 256):
        checkpoint_execution(step=True)
    return size


def _quoted_field(text: str, start: int) -> tuple[int, int]:
    """Locate the closing quote and count the doubled quotes that collapse."""
    escapes = 0
    while True:
        quote = text.find('"', start)
        if quote < 0:
            raise ValueError("CSV has an unterminated quoted field")
        if quote + 1 == len(text) or text[quote + 1] != '"':
            return quote, escapes
        escapes += 1
        if escapes % 256 == 0:
            checkpoint_execution()
        start = quote + 2


def _fields(text: str) -> Iterator[tuple[int, int, int, bool]]:
    """Validate the document and yield field spans without copying their text."""
    offset = 1 if text.startswith("\ufeff") else 0
    cells = rows = 0
    while offset < len(text):
        if rows == MAX_ROWS:
            raise ValueError("CSV exceeds the row limit")
        rows += 1
        columns = 0
        while True:
            if columns == MAX_COLUMNS or cells == MAX_CELLS:
                raise ValueError("CSV exceeds the column or cell limit")
            if cells % 256 == 0:
                checkpoint_execution()
            columns += 1
            cells += 1
            if offset < len(text) and text[offset] == '"':
                start = offset + 1
                end, escapes = _quoted_field(text, start)
                offset = end + 1
            else:
                start = offset
                match = _UNQUOTED_FIELD.match(text, start)
                assert match is not None  # The pattern includes the empty field.
                end = offset = match.end()
                escapes = 0
            if offset < len(text):
                separator = text[offset]
                offset += 1
                if separator == ",":
                    yield start, end, escapes, False
                    continue
                if separator == "\r":
                    if offset == len(text) or text[offset] != "\n":
                        raise ValueError("CSV requires LF or CRLF between records")
                    offset += 1
                elif separator != "\n":
                    raise ValueError(
                        "CSV has an unexpected quote or data after a quote"
                    )
            yield start, end, escapes, True
            break


def parse(text: str) -> list[list[str]]:
    """Reserve decoded text and row and field slots before constructing a table."""
    _text_size(text)
    # Every removed character (BOM, delimiter or quote) is a single UTF-16
    # unit. All non-BMP characters in a valid document belong to fields.
    units = utf16_units(text) - len(text)
    for start, end, escapes, last in _fields(text):
        units += end - start - escapes + 1 + int(last)
    charge_sequence_result(units)
    rows: list[list[str]] = []
    row: list[str] = []
    for start, end, escapes, last in _fields(text):
        if not row:
            checkpoint_execution(step=True)
        checkpoint_execution(step=True)
        field = text[start:end]
        row.append(field.replace('""', '"') if escapes else field)
        if last:
            rows.append(row)
            row = []
    return rows


def stringify(rows: object) -> str:
    """Measure a bounded snapshot before escaping and joining any text."""
    if type(rows) is not list:
        raise TypeError("CSV requires a list of records")
    snapshot = rows[: MAX_ROWS + 1]
    if len(snapshot) > MAX_ROWS:
        raise ValueError("CSV exceeds the row limit")
    plan: list[list[tuple[str, bool]]] = []
    total_bytes = units = cells = 0
    for row in snapshot:
        if type(row) is not list:
            raise TypeError("CSV requires a nonempty list of fields for each record")
        fields = row[: MAX_COLUMNS + 1]
        if not fields:
            raise TypeError("CSV requires a nonempty list of fields for each record")
        cells += len(fields)
        if len(fields) > MAX_COLUMNS or cells > MAX_CELLS:
            raise ValueError("CSV exceeds the column or cell limit")
        checkpoint_execution(step=True)
        record: list[tuple[str, bool]] = []
        punctuation = len(fields) + 1  # Commas and CRLF.
        total_bytes += punctuation
        units += punctuation
        for value in fields:
            checkpoint_execution(step=True)
            total_bytes += _text_size(value)
            quote = (
                (not value and len(fields) == 1)
                or value.startswith("\ufeff")
                or any(character in value for character in ',"\r\n')
            )
            if quote:
                extra = 2 + value.count('"')
                total_bytes += extra
                units += extra
            if total_bytes > MAX_BYTES:
                raise ValueError("CSV exceeds the UTF-8 byte limit")
            units += utf16_units(value)
            record.append((value, quote))
        plan.append(record)
    charge_sequence_result(units)
    records = []
    for record in plan:
        checkpoint_execution()
        records.append(
            ",".join(
                '"' + value.replace('"', '""') + '"' if quote else value
                for value, quote in record
            )
            + "\r\n"
        )
    return "".join(records)
