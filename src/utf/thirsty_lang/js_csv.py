"""Conditional JavaScript bindings for the shared CSV codec."""

import json

from utf.thirsty_lang.csv_codec import (
    MAX_BYTES,
    MAX_CELLS,
    MAX_COLUMNS,
    MAX_ROWS,
    MODULE,
)

CSV_RUNTIME = (
    f"\nconst __csvMaxBytes = {MAX_BYTES}, __csvMaxRows = {MAX_ROWS};\n"
    f"const __csvMaxColumns = {MAX_COLUMNS}, __csvMaxCells = {MAX_CELLS};\n"
    + r"""
function __csvRows(rows, request) {
  if (!Array.isArray(rows)) throw new TypeError('CSV requires a list of records');
  if (rows.length > __csvMaxRows) throw new RangeError('CSV exceeds the row limit');
  let cells = 0, bytes = 0;
  for (const row of rows) {
    if (!Array.isArray(row) || row.length === 0) {
      throw new TypeError('CSV requires a nonempty list of fields for each record');
    }
    cells += row.length;
    if (row.length > __csvMaxColumns || cells > __csvMaxCells) {
      throw new RangeError('CSV exceeds the column or cell limit');
    }
    if (request) __step('CSV record');
    for (const field of row) {
      if (typeof field !== 'string') throw new TypeError('CSV requires text fields');
      bytes += request ? __textSize(field) : Buffer.byteLength(field, 'utf8');
      if (bytes > __csvMaxBytes) throw new RangeError('CSV exceeds the UTF-8 byte limit');
    }
  }
  return rows;
}
"""
    + f"__stdlib.set({json.dumps(MODULE)}, () => new Map([\n"
    + r"""
  ['parse', __stdlibFunction(value => {
    if (__textSize(value) > __csvMaxBytes) throw new RangeError('CSV exceeds the UTF-8 byte limit');
    return __broker('csv-parse', {value});
  }, 1)],
  ['stringify', __stdlibFunction(value => {
    __csvRows(value, true);
    return __broker('csv-stringify', {value});
  }, 1)],
]));
"""
)
