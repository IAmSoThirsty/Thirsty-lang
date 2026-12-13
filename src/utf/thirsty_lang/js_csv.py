"""Conditional JavaScript bindings for the shared CSV codec."""

import json

from utf.thirsty_lang.csv_codec import (
    MAX_BYTES,
    MAX_CELLS,
    MAX_COLUMNS,
    MAX_RESULT_UNITS,
    MAX_ROWS,
    MODULE,
)

CSV_RUNTIME = (
    f"\nconst __csvMaxBytes = {MAX_BYTES}, __csvMaxRows = {MAX_ROWS};\n"
    f"const __csvMaxColumns = {MAX_COLUMNS}, __csvMaxCells = {MAX_CELLS};\n"
    f"const __csvMaxUnits = {MAX_RESULT_UNITS};\n"
    + r"""
function __csvTextBytes(value, request) {
  if (typeof value !== 'string') throw new TypeError('CSV requires text fields');
  if (value.length > __csvMaxBytes) throw new RangeError('CSV exceeds the UTF-8 byte limit');
  if (value.includes('\0')) throw new TypeError('CSV text contains NUL');
  if (/[\ud800-\udfff]/u.test(value)) throw new TypeError('CSV contains an invalid Unicode scalar');
  const size = Buffer.byteLength(value, 'utf8');
  if (size > __csvMaxBytes) throw new RangeError('CSV exceeds the UTF-8 byte limit');
  if (request) __textSize(value);
  return size;
}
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
    if (request) {
      __step('CSV record');
      bytes += row.length + 1;
    }
    for (const field of row) {
      if (request) __step('CSV field');
      bytes += __csvTextBytes(field, request);
      if (request && ((!field && row.length === 1) || field.startsWith('\ufeff') || /[,"\r\n]/.test(field))) {
        bytes += 2;
        for (let i = field.indexOf('"'); i >= 0; i = field.indexOf('"', i + 1)) bytes++;
      }
      if (bytes > __csvMaxBytes) throw new RangeError('CSV exceeds the UTF-8 byte limit');
    }
  }
  return rows;
}
function __parseCsv(value) {
  __csvTextBytes(value, true);
  const rows = __broker('csv-parse', {value, result_units: __resultUnitLimit(__csvMaxUnits)});
  // The broker checked the cap before serialization. Debit this run's actual
  // reply outside broker validation, where stops retain their terminal status.
  let units = rows.length;
  for (const row of rows) {
    units += row.length;
    for (const field of row) units += field.length;
  }
  __reserveSequenceUnits(units);
  for (const row of rows) {
    __step('CSV record');
    for (let i = 0; i < row.length; i++) __step('CSV field');
  }
  return rows;
}
"""
    + f"__stdlib.set({json.dumps(MODULE)}, () => new Map([\n"
    + r"""
  ['parse', __stdlibFunction(__parseCsv, 1)],
  ['stringify', __stdlibFunction(value => {
    __csvRows(value, true);
    const text = __broker('csv-stringify', {value, result_units: __resultUnitLimit(__csvMaxUnits)});
    __reserveSequenceUnits(text.length);
    return text;
  }, 1)],
]));
"""
)
