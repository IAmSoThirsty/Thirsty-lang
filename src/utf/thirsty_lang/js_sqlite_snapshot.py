"""Typed transport for the optional governed Node SQLite snapshot library."""

import json
import re
from collections.abc import Callable

from utf.thirsty_lang.js_input import decode_file_hex
from utf.thirsty_lang.sqlite_snapshot import (
    MAX_COLUMNS,
    MAX_DATABASE_BYTES,
    MAX_PARAMETER_BYTES,
    MAX_PARAMETERS,
    MAX_RESULT_BYTES,
    MAX_ROWS,
    MAX_SQL_BYTES,
    MODULE,
    SqlValue,
    execute_snapshot,
)

OPERATION = "sqlite-query-snapshot"
_INT = re.compile(r"-?(?:0|[1-9][0-9]{0,18})")
_REAL = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")


def _decode_octets(value: object, limit: int) -> bytes:
    if type(value) is not str or len(value) > 2 * limit:
        raise ValueError("Invalid SQLite snapshot octet payload")
    return decode_file_hex(value)


def _decode_parameter(value: object, remaining: int) -> tuple[SqlValue, int]:
    if value is None and remaining >= 1:
        return None, 1
    if type(value) is str and len(value) <= remaining:
        size = len(value.encode("utf-8"))
        if size <= remaining:
            return value, size
    if type(value) is list and len(value) == 2:
        tag, text = value
        if tag == "blob":
            payload = _decode_octets(text, remaining)
            return payload, len(payload)
        if type(text) is str and len(text) <= 32 and remaining >= 8:
            if tag == "int" and _INT.fullmatch(text):
                return int(text), 8
            if tag == "real" and _REAL.fullmatch(text):
                return float(text), 8
    raise ValueError("Invalid SQLite snapshot parameter payload")


def _encode_result(value: SqlValue) -> object:
    if type(value) is bytes:
        return ["blob", value.hex()]
    if type(value) is int:
        return ["int", str(value)]
    if type(value) is float:
        return ["real", repr(value)]
    return value


def snapshot_response(request: object, checkpoint: Callable[[], None]) -> bytes:
    if type(request) is not dict or set(request) != {"database", "sql", "parameters"}:
        raise ValueError("Invalid SQLite snapshot request")
    raw_params = request["parameters"]
    remaining = MAX_PARAMETER_BYTES

    def decode(value: object) -> SqlValue:
        nonlocal remaining
        param, size = _decode_parameter(value, remaining)
        remaining -= size
        return param

    params: list[SqlValue] | dict[str, SqlValue]
    if type(raw_params) is list and len(raw_params) <= MAX_PARAMETERS:
        params = [decode(value) for value in raw_params]
    elif type(raw_params) is dict and len(raw_params) <= MAX_PARAMETERS:
        params = {}
        for key, value in raw_params.items():
            if not key or "\x00" in key or len(key) > MAX_SQL_BYTES:
                raise ValueError("Invalid SQLite snapshot parameter name")
            size = len(key.encode("utf-8"))
            if size > MAX_SQL_BYTES or size > remaining:
                raise ValueError("SQLite snapshot exceeds the parameter byte limit")
            remaining -= size
            params[key] = decode(value)
    else:
        raise ValueError("Invalid SQLite snapshot parameter inventory")
    database = _decode_octets(request["database"], MAX_DATABASE_BYTES)
    rows = execute_snapshot(database, request["sql"], params, checkpoint=checkpoint)
    wire = [
        [[name, _encode_result(value)] for name, value in record.items()]
        for record in rows
    ]
    return json.dumps(wire, ensure_ascii=True, allow_nan=False).encode("ascii")


SQLITE_SNAPSHOT_RUNTIME = (
    f"\nconst __sqlDbLimit = {MAX_DATABASE_BYTES}, __sqlTextLimit = {MAX_SQL_BYTES};\n"
    f"const __sqlParamLimit = {MAX_PARAMETERS}, __sqlParamBytes = {MAX_PARAMETER_BYTES};\n"
    f"const __sqlRows = {MAX_ROWS}, __sqlColumns = {MAX_COLUMNS}, __sqlResultBytes = {MAX_RESULT_BYTES};\n"
    + r"""
function __sqlBuffer(value, limit) {
  const source = __immutableSequences.get(value);
  if (source?.kind !== 'bytes') throw new TypeError('SQLite snapshot requires immutable bytes');
  if (source.items.length > limit) throw new RangeError('SQLite snapshot exceeds its byte limit');
  const buffer = Buffer.alloc(source.items.length);
  for (let index = 0; index < buffer.length; index++) {
    if ((index & 255) === 0) __step('SQLite snapshot octets');
    buffer[index] = Number(source.items[index]);
  }
  return buffer;
}
function __sqlParams(params) {
  const tuple = __immutableSequences.get(params);
  if (tuple?.kind === 'tuple') params = tuple.items;
  const named = params instanceof Map;
  if (!named && !Array.isArray(params)) throw new TypeError('Expected SQLite snapshot parameters');
  if ((named ? params.size : params.length) > __sqlParamLimit) throw new RangeError('Too many SQLite snapshot parameters');
  let remaining = __sqlParamBytes;
  function spend(bytes) {
    if (bytes > remaining) throw new RangeError('SQLite snapshot exceeds the parameter byte limit');
    remaining -= bytes;
  }
  function encode(value) {
    __step('SQLite snapshot parameter');
    if (value === null) {
      spend(1);
      return null;
    }
    if (typeof value === 'string') {
      spend(__textSize(value));
      return value;
    }
    if (typeof value === 'bigint' && value >= -(1n << 63n) && value < (1n << 63n)) {
      spend(8);
      return ['int', value.toString()];
    }
    if (typeof value === 'number' && Number.isFinite(value)) {
      spend(8);
      return ['real', Object.is(value, -0) ? '-0' : value.toString()];
    }
    const bytes = __sqlBuffer(value, remaining);
    spend(bytes.length);
    return ['blob', bytes.toString('hex')];
  }
  if (!named) return params.map(encode);
  const entries = [];
  for (const [name, value] of params) {
    if (typeof name !== 'string' || !name || name.includes('\0')) {
      throw new TypeError('Invalid SQLite snapshot parameter name');
    }
    const size = __textSize(name);
    if (size > __sqlTextLimit) throw new RangeError('SQLite snapshot parameter name exceeds its byte limit');
    spend(size);
    entries.push([name, encode(value)]);
  }
  return Object.fromEntries(entries);
}
function __sqlDecodeRows(rows) {
  if (!Array.isArray(rows) || rows.length > __sqlRows) throw new Error('Invalid SQLite snapshot rows');
  let resultBytes = 0;
  function spend(bytes) {
    resultBytes += bytes;
    if (resultBytes > __sqlResultBytes) throw new Error('SQLite snapshot reply exceeds its byte limit');
  }
  return rows.map(row => {
    if (!Array.isArray(row) || row.length > __sqlColumns) throw new Error('Invalid SQLite snapshot row');
    const values = new __GuestDictionary();
    for (const entry of row) {
      if (!Array.isArray(entry) || entry.length !== 2 || typeof entry[0] !== 'string' ||
          !entry[0] || values.has(entry[0])) throw new Error('Invalid SQLite snapshot column');
      const [name, value] = entry;
      spend(Buffer.byteLength(name, 'utf8') + 2);
      if (value === null || typeof value === 'string') {
        spend(value === null ? 1 : Buffer.byteLength(value, 'utf8'));
        values.set(name, value);
      } else if (Array.isArray(value) && value.length === 2 && typeof value[1] === 'string') {
        const [kind, data] = value;
        if (kind === 'int' && /^-?(?:0|[1-9][0-9]{0,18})$/.test(data)) {
          const integer = BigInt(data);
          if (integer < -(1n << 63n) || integer >= (1n << 63n)) throw new Error('Invalid SQLite snapshot integer');
          spend(8);
          values.set(name, integer);
        } else if (kind === 'real' && /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$/.test(data) &&
                   Number.isFinite(Number(data))) {
          spend(8);
          values.set(name, Number(data));
        } else if (kind === 'blob' && data.length % 2 === 0 && !/[^0-9a-f]/.test(data)) {
          spend(data.length / 2);
          values.set(name, __immutable('bytes', Array.from(Buffer.from(data, 'hex'), byte => BigInt(byte))));
        } else {
          throw new Error('Invalid SQLite snapshot value');
        }
      } else {
        throw new Error('Invalid SQLite snapshot value');
      }
    }
    return values;
  });
}
"""
    + f"__stdlib.set({json.dumps(MODULE)}, () => new Map([\n"
    + r"""
  ['query_snapshot', __stdlibFunction((database, sql, parameters = []) => {
    if (__textSize(sql) > __sqlTextLimit) throw new RangeError('SQLite snapshot exceeds the SQL byte limit');
    return __broker('sqlite-query-snapshot', {value: {
      database: __sqlBuffer(database, __sqlDbLimit).toString('hex'),
      sql,
      parameters: __sqlParams(parameters),
    }});
  }, 2, 3)],
]));
"""
)
