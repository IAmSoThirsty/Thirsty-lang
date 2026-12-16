"""Portable standard-library bindings for verified Node artifacts."""

import json
import math
import re
from datetime import date, time

from utf.thirsty_lang import toml_codec
from utf.thirsty_lang.async_dns import MODULE as ASYNC_DNS_MODULE
from utf.thirsty_lang.async_https import MODULE as ASYNC_HTTPS_MODULE
from utf.thirsty_lang.binary_codec import MODULE as BINARY_MODULE
from utf.thirsty_lang.casing_tools import MODULE as CASING_MODULE
from utf.thirsty_lang.crypto_tools import MODULE as CRYPTO_MODULE
from utf.thirsty_lang.csv_codec import MODULE as CSV_MODULE
from utf.thirsty_lang.decimal_statistics import MODULE as STATISTICS_MODULE
from utf.thirsty_lang.decimal_value import MODULE as DECIMAL_MODULE
from utf.thirsty_lang.dns_tools import MODULE as DNS_MODULE
from utf.thirsty_lang.grapheme_tools import MODULE as GRAPHEME_MODULE
from utf.thirsty_lang.https_stream import MODULE as HTTPS_STREAM_MODULE
from utf.thirsty_lang.https_tools import MODULE as HTTPS_MODULE
from utf.thirsty_lang.js_input import (
    FILE_CHUNK_BYTES_PER_STEP,
    FILE_CHUNK_MAX_OFFSET,
    FILE_CHUNKS_MODULE,
    READ_TARGETS,
)
from utf.thirsty_lang.js_path import PATH_MODULE, PATH_RUNTIME
from utf.thirsty_lang.js_time import TIME_RUNTIME
from utf.thirsty_lang.js_tscgb import TSCGB_MODULE
from utf.thirsty_lang.json_schema import (
    JSON_INTEGER_DIGITS,
    JSON_MAX_DEPTH,
    JSON_MAX_NODES,
    JSON_MAX_RESULT_UNITS,
    JSON_TEXT_LIMIT,
)
from utf.thirsty_lang.range_value import RANGE_INTEGER_BITS, RANGE_MODULE
from utf.thirsty_lang.sequences import (
    COLLECTION_KEY_BYTES_PER_STEP,
    MAX_COLLECTION_KEY_DEPTH,
    MAX_COLLECTION_KEY_NODES,
    RESERVOIR_MODULE,
)
from utf.thirsty_lang.sqlite_snapshot import MODULE as SQLITE_MODULE
from utf.thirsty_lang.task_operations import MODULE as TASK_OPERATIONS_MODULE
from utf.thirsty_lang.text_tools import (
    MAX_PARTS,
    MAX_TEXT_BYTES,
    NORMALIZATION_FORMS,
    SPLIT_WHITESPACE,
    TEXT_MODULE,
    WHITE_SPACE,
)
from utf.thirsty_lang.time_tools import TIME_MODULE
from utf.thirsty_lang.timezone_tools import MODULE as TIMEZONE_MODULE
from utf.thirsty_lang.unfold_value import UNFOLD_MODULE
from utf.thirsty_lang.url_tools import MODULE as URL_MODULE

NODE_MODULES = (
    DECIMAL_MODULE,
    STATISTICS_MODULE,
    TIME_MODULE,
    TIMEZONE_MODULE,
    URL_MODULE,
    DNS_MODULE,
    ASYNC_DNS_MODULE,
    ASYNC_HTTPS_MODULE,
    TASK_OPERATIONS_MODULE,
    HTTPS_MODULE,
    HTTPS_STREAM_MODULE,
    TEXT_MODULE,
    GRAPHEME_MODULE,
    CASING_MODULE,
    BINARY_MODULE,
    PATH_MODULE,
    RANGE_MODULE,
    RESERVOIR_MODULE,
    UNFOLD_MODULE,
    "thirst::collections",
    "thirst::json",
    CSV_MODULE,
    toml_codec.MODULE,
    "thirst::yaml",
    "thirst::log",
    "thirst::test",
    CRYPTO_MODULE,
    SQLITE_MODULE,
    TSCGB_MODULE,
    *dict.fromkeys(module for module, _ in READ_TARGETS.values()),
)
NODE_BUILTINS = {
    "length": "__length",
    "size": "__length",
    "push": "__push",
    "contains": "__contains",
    "get": "__builtinGet",
    "pop": "__pop",
    "split": "__splitFields",
    "abs": "__absoluteValue",
    "min": "__minimum",
    "max": "__maximum",
}
JSON_WIRE_LIMIT = 16 * JSON_TEXT_LIMIT
_JSON_INTEGER_LIMIT = 10**JSON_INTEGER_DIGITS


def _json_value(value: object, *, encode: bool, toml: bool = False) -> object:
    """Translate exact JSON values without rounding integers or reordering maps."""
    remaining = JSON_MAX_NODES

    def visit(item: object, depth: int) -> object:
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > JSON_MAX_DEPTH:
            raise ValueError("JSON value exceeds the Node depth or size limit")
        if item is None or type(item) in (bool, str):
            return item
        if encode:
            if type(item) is int:
                if not -_JSON_INTEGER_LIMIT < item < _JSON_INTEGER_LIMIT:
                    raise ValueError(
                        f"JSON integer exceeds the {JSON_INTEGER_DIGITS}-digit Node limit"
                    )
                return ["int", str(item)]
            if toml and isinstance(item, (date, time)):
                return [type(item).__name__, toml_codec.calendar_wire(item)]
            if type(item) is float and (toml or math.isfinite(item)):
                return ["float", repr(item)]
            if type(item) is list:
                return ["list", [visit(member, depth + 1) for member in item]]
            if type(item) is dict and all(type(key) is str for key in item):
                return [
                    "dict",
                    [[key, visit(member, depth + 1)] for key, member in item.items()],
                ]
        elif type(item) is list and len(item) == 2:
            tag, payload = item
            if toml and type(payload) is str:
                if tag in ("date", "time", "datetime"):
                    return toml_codec.from_calendar(tag, payload)
                if tag == "float" and payload in ("inf", "-inf", "nan"):
                    return float(payload)
            if tag == "int" and type(payload) is str:
                if len(payload.removeprefix("-")) > JSON_INTEGER_DIGITS:
                    raise ValueError(
                        f"JSON integer exceeds the {JSON_INTEGER_DIGITS}-digit Node limit"
                    )
                if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", payload):
                    return int(payload)
            if tag == "float" and type(payload) is str:
                if re.fullmatch(
                    r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", payload
                ):
                    value = float(payload)
                    if math.isfinite(value):
                        return value
            if tag == "list" and type(payload) is list:
                return [visit(member, depth + 1) for member in payload]
            if tag == "dict" and type(payload) is list:
                mapped: dict[str, object] = {}
                for pair in payload:
                    if (
                        type(pair) is not list
                        or len(pair) != 2
                        or type(pair[0]) is not str
                        or pair[0] in mapped
                    ):
                        raise ValueError("Invalid JSON wire dictionary entry")
                    mapped[pair[0]] = visit(pair[1], depth + 1)
                return mapped
        raise ValueError("Invalid portable JSON value")

    return visit(value, 0)


GUEST_OPERATION_FAILED = 3
SEQUENCE_STOP_STATUS = 78


class GuestOperationError(ValueError):
    """A data failure from a valid admitted private operation."""


def json_value_reply(value: object) -> bytes:
    """Encode a structured reference value for the private Node data channel."""
    return _json_reply(_json_value(value, encode=True))


def configuration_response(operation: str, value: object) -> bytes:
    """Keep wire errors terminal, malformed guest data recoverable and private."""
    from utf.thirsty_lang.module_system import (
        NO_AMBIENT_STDLIB_EXPORTS,
        resolve_import,
        validate_stdlib_exports,
    )

    if operation in ("toml-parse", "toml-dump"):
        namespace, label = toml_codec.MODULE, "TOML"
    elif operation in ("yaml-parse", "yaml-dump"):
        namespace, label = "thirst::yaml", "YAML"
    else:
        raise ValueError("Unknown configuration operation")
    toml = namespace == toml_codec.MODULE
    codec = resolve_import(namespace)
    validate_stdlib_exports(namespace, codec)
    if (
        type(codec) is not dict
        or not {"parse", "dump"} <= NO_AMBIENT_STDLIB_EXPORTS[namespace]
    ):
        raise ValueError(f"Invalid reference {label} module")
    if operation in ("toml-parse", "yaml-parse"):
        if type(value) is not str:
            raise ValueError(f"Expected {label} text")
        try:
            document = codec["parse"](value)
        except (ValueError, TypeError, RecursionError) as error:
            raise GuestOperationError(f"Invalid {label} document") from error
        if toml and type(document) is not dict:
            raise ValueError("Invalid TOML table response")
        return _json_reply(_json_value(document, encode=True, toml=toml))
    decoded = _json_value(value, encode=False, toml=toml)
    try:
        text = codec["dump"](decoded)
    except (ValueError, TypeError, RecursionError) as error:
        raise GuestOperationError(f"Invalid {label} value") from error
    if type(text) is not str or len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError(f"Invalid {label} text response")
    return _json_reply(text)


def toml_response(operation: str, value: object) -> bytes:
    """Keep the TOML-only private entry point restricted to its two operations."""
    if operation not in ("toml-parse", "toml-dump"):
        raise ValueError("Unknown TOML operation")
    return configuration_response(operation, value)


def json_response(operation: str, value: object, schema: object = None) -> bytes:
    """Use the reference codec and return a bounded private Node reply."""
    from utf.thirsty_lang.module_system import (
        NO_AMBIENT_STDLIB_EXPORTS,
        resolve_import,
        validate_stdlib_exports,
    )

    namespace = "thirst::json"
    codec = resolve_import(namespace)
    validate_stdlib_exports(namespace, codec)
    methods = {"parse", "stringify"}
    if operation == "json-parse-checked":
        methods.add("parse_checked")
    if not methods <= NO_AMBIENT_STDLIB_EXPORTS[namespace]:
        raise ValueError("Portable JSON requires a codec without ambient effects")
    if type(codec) is not dict:
        raise TypeError("reference JSON namespace unavailable")
    if operation in ("json-parse", "json-parse-checked"):
        if type(value) is not str or (
            operation == "json-parse-checked" and type(schema) is not str
        ):
            raise ValueError("invalid private JSON parse request")
        try:
            if len(value.encode("utf-8")) > JSON_TEXT_LIMIT:
                raise ValueError("JSON parse requires text of at most 1 MiB")
            if operation == "json-parse-checked":
                parsed = codec["parse_checked"](value, schema)
            else:
                parsed = codec["parse"](value)
            return json_value_reply(parsed)
        except (ValueError, RecursionError) as error:
            raise GuestOperationError(str(error)) from error
    elif operation == "json-stringify":
        # Invalid wire tags are protocol failures. Invalid guest data is recoverable.
        decoded = _json_value(value, encode=False)
        try:
            text = codec["stringify"](decoded)
        except (ValueError, RecursionError) as error:
            raise GuestOperationError(str(error)) from error
        if not isinstance(text, str):
            raise TypeError("Reference JSON codec returned a non-string result")
        if len(text.encode("utf-8")) > JSON_TEXT_LIMIT:
            raise GuestOperationError("JSON text exceeds the 1 MiB Node limit")
        result = text
    else:
        raise ValueError("Unknown JSON operation")
    return _json_reply(result)


def _json_reply(result: object) -> bytes:
    response = json.dumps(result, ensure_ascii=True, allow_nan=False).encode("ascii")
    if len(response) > JSON_WIRE_LIMIT:
        raise GuestOperationError("JSON reply exceeds the Node transport limit")
    return response


NODE_STDLIB = (
    TIME_RUNTIME
    + PATH_RUNTIME
    + f"const __textMaxBytes = {MAX_TEXT_BYTES}, __textMaxParts = {MAX_PARTS};\n"
    + f"const __jsonMaxNodes = {JSON_MAX_NODES}, __jsonMaxDepth = {JSON_MAX_DEPTH};\n"
    + f"const __jsonMaxResultUnits = {JSON_MAX_RESULT_UNITS};\n"
    + f"const __jsonContentLimit = {JSON_TEXT_LIMIT};\n"
    + f"const __keyBytesPerStep = {COLLECTION_KEY_BYTES_PER_STEP};\n"
    + f"const __keyDepth = {MAX_COLLECTION_KEY_DEPTH}, __keyNodes = {MAX_COLLECTION_KEY_NODES};\n"
    + f"const __textWhitespace = new Set({json.dumps(WHITE_SPACE)});\n"
    + f"const __splitWhitespace = new Set({json.dumps(SPLIT_WHITESPACE)});\n"
    + f"const __normalizationForms = {json.dumps(NORMALIZATION_FORMS)};\n"
    + r"""
function __member(value, name, loc) {
/*__SOURCE_MEMBER_READ__*/  if (value instanceof Map) return value.has(name) ? value.get(name) : null;
  const declared = __enumMembers.get(value);
  if (declared) {
    if (!declared.variants.has(name)) throw new Error(loc + ': ' + declared.name + ' has no variant ' + name);
    return declared.variants.get(name);
  }
  const result = __resultValues.get(value);
  if (result) {
    switch (name) {
      case 'is_ok': return result.ok;
      case 'is_err': return !result.ok;
      case 'value': return result.ok ? result.payload : null;
      case 'error': return result.ok ? null : result.payload;
      case 'unwrap':
      case 'unwrap_error':
        return __stdlibFunction(() => {
          if ((name === 'unwrap') !== result.ok) {
            throw new Error(result.ok ? 'Cannot unwrap a success as a failure' : 'Cannot unwrap a failure as a success');
          }
          return result.payload;
        }, 0);
      default: throw new Error(loc + ': Result has no field ' + name);
    }
  }
  const nominal = __nominalValues.get(value);
/*__FOUNTAIN_MEMBER__*/  if (nominal?.kind === 'range' && name === 'length') return nominal.length;
  if (nominal?.record) {
    if (!nominal.record.has(name)) throw new Error(loc + ': ' + nominal.name + ' has no field ' + name);
    return nominal.record.get(name);
  }
  throw new TypeError(loc + ': member access requires a dictionary, struct, or enum constructor');
}
const __callParameters = new WeakMap();
function __orderCall(fn, args, names) {
  const signature = __callParameters.get(fn);
  if (!signature) throw new TypeError('This callable does not support named arguments');
  const [parameters, required] = signature;
  if (args.length > parameters.length || names.length > args.length) {
    throw new TypeError('Argument count mismatch: expected at most ' + parameters.length + ', got ' + args.length);
  }
  const positional = args.length - names.length;
  const order = Array.from(parameters, (_, index) => index < positional ? index : -1);
  const byName = new Map(parameters.map((name, index) => [name, index]));
  for (const [source, name] of names.entries()) {
    const target = byName.get(name);
    if (target === undefined) throw new TypeError("Unknown named argument '" + name + "'");
    if (order[target] !== -1) throw new TypeError("Multiple values for parameter '" + name + "'");
    order[target] = positional + source;
  }
  for (let index = 0; index < required; index++) {
    if (order[index] === -1) throw new TypeError("Missing required argument '" + parameters[index] + "'");
  }
  return order.map(index => index === -1 ? undefined : args[index]);
}
function __call(fn, args, loc, names) {
  if (typeof fn !== 'function') throw new TypeError(loc + ': expected a callable');
  __step(loc);
  if (__callDepth >= __maxCallDepth) __stop('call depth limit exceeded', loc);
  if (names) args = __orderCall(fn, args, names);
  __callDepth++;
  try {
    const mode = __moduleModes.get(fn);
    return mode ? __inMode(mode[0], mode[1], () => fn(...args), mode[2]) : fn(...args);
  } finally {
    __callDepth--;
  }
}
function __stdlibFunction(fn, minimum, maximum = minimum) {
  return __captureMode((...args) => {
    if (args.length < minimum || args.length > maximum) throw new TypeError('Argument count mismatch');
    return fn(...args);
  });
}
function __mapping(value) {
  if (!(value instanceof Map)) throw new TypeError('Expected a dictionary');
  return value;
}
function __sequence(value) {
  value = __immutableSequences.get(value)?.items ?? value;
  if (!Array.isArray(value) && !(value instanceof __GuestSet)) throw new TypeError('Expected a list, tuple, bytes, or ordered set');
  return value;
}
function __checkedByte(value) {
  if (typeof value !== 'bigint' || value < 0n || value > 255n) {
    throw new RangeError('Bytes require integers from 0 to 255');
  }
  return value;
}
function __encodeUtf8(value) {
  if (typeof value !== 'string') throw new TypeError('encode_utf8 requires a String');
  let size = 0;
  for (const point of value) {
    __step('encode_utf8');
    const code = point.codePointAt(0);
    if (code >= 0xd800 && code <= 0xdfff) throw new TypeError('Invalid Unicode for UTF-8 encoding');
    size += Buffer.byteLength(point, 'utf8');
    if (size > __sequenceLimit) throw new RangeError('JS sequence resource limit exceeded');
  }
  __reserveSequenceUnits(size);
  return __immutable('bytes', __copySequence(Buffer.from(value, 'utf8'), 'encode_utf8', BigInt));
}
function __decodeUtf8(value) {
  const input = Buffer.from(__collectionSnapshot(value, false, item => Number(__checkedByte(item))));
  // Validate across chunk boundaries and count UTF-16 units without retaining
  // the entire string. A leading byte order mark is data on both hosts.
  const decoder = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
  let units = 0;
  try {
    for (let start = 0; start < input.length; start += 4096) {
      const end = start + 4096;
      units += decoder.decode(input.subarray(start, end), {stream: end < input.length}).length;
    }
  } catch (error) {
    if (error.code !== 'ERR_ENCODING_INVALID_ENCODED_DATA') throw error;
    throw new TypeError('Invalid UTF-8 bytes');
  }
  __reserveSequenceUnits(units);
  return input.toString('utf8');
}
// Use one identity table for both operands of an operation. Only integer IDs
// enter a composite signature, so strings cannot impersonate a tuple or set.
function __collectionKeys() {
  const atoms = new Map(), structures = new Map();
  let next = 0, remember;
  function intern(table, key) {
    if (!table.has(key)) {
      if (!remember) return -1;  // A miss never enters a persistent dictionary index.
      table.set(key, next++);
    }
    return table.get(key);
  }
  let remaining;
  function visit(value, depth) {
    if (depth > __keyDepth || --remaining < 0) throw new RangeError('Collection key traversal limit exceeded');
    if (value === null || typeof value === 'string' || typeof value === 'bigint') return intern(atoms, value);
    if (typeof value === 'boolean') return intern(atoms, BigInt(value));
    if (typeof value === 'number' && Number.isFinite(value)) {
      return intern(atoms, Number.isInteger(value) ? BigInt(value) : value);
    }
    // Plain variants are singletons. Each payload construction has its own
    // identity, even when its fields alias the same mutable guest values.
    const nominal = __nominalValues.get(value);
    if (nominal?.kind === 'enum' || nominal?.kind === 'enum_payload') return intern(atoms, value);
    const sequence = __immutableSequences.get(value);
    if (sequence?.kind === 'bytes') {
      const bytes = Buffer.alloc(sequence.items.length);
      for (let i = 0; i < sequence.items.length; i++) {
        if (i % __keyBytesPerStep === 0) __step('bytes key');
        bytes[i] = Number(sequence.items[i]);
      }
      return intern(structures, 'bytes:' + bytes.toString('base64'));
    }
    if (sequence?.kind !== 'tuple' && !(value instanceof __GuestSet)) {
      throw new TypeError('Collection keys and set members must be finite immutable guest values');
    }
    const ids = [];
    for (const child of sequence ? sequence.items : value) {
      __step('collection key');
      ids.push(visit(child, depth + 1));
    }
    if (!sequence) ids.sort((a, b) => a - b);
    return intern(structures, (sequence ? 'tuple:' : 'set:') + ids.join(','));
  }
  return (value, insert = true) => {
    remember = insert;
    remaining = __keyNodes;
    return visit(value, 0);
  };
}
// Keep string slots unchanged. Other slots are private structural IDs; expose
// the original guest keys, including the sign of a first -0.0, on every walk.
class __GuestDictionary extends Map {
  #keyOf;
  #originals;
  constructor(entries = []) {
    super();
    for (const [key, value] of entries) this.set(key, value);
  }
  #slot(key, insert = false) {
    if (typeof key === 'string') return key;
    this.#keyOf ??= __collectionKeys();
    // Validate the entire key before retaining anything. Lookups, rejected
    // members and failed contract checks cannot grow the identity tables.
    let id = this.#keyOf(key, false);
    if (insert) {
      if (id === -1) id = this.#keyOf(key);
      this.#originals ??= new Map();
      if (!this.#originals.has(id)) this.#originals.set(id, key);
    }
    return id;
  }
  has(key) { return super.has(this.#slot(key)); }
  get(key) { return super.get(this.#slot(key)); }
  set(key, value) { return super.set(this.#slot(key, true), value); }
  delete(key) {
    const slot = this.#slot(key);
    this.#originals?.delete(slot);
    return super.delete(slot);
  }
  clear() {
    this.#originals = this.#keyOf = undefined;
    super.clear();
  }
  *keys() {
    for (const slot of super.keys()) yield typeof slot === 'string' ? slot : this.#originals.get(slot);
  }
  *entries() {
    for (const [slot, value] of super.entries()) {
      yield [typeof slot === 'string' ? slot : this.#originals.get(slot), value];
    }
  }
  [Symbol.iterator]() { return this.entries(); }
  forEach(fn, receiver) {
    for (const [key, value] of this) fn.call(receiver, value, key, this);
  }
}
function __equalSets(a, b) {
  for (const item of a) {
    __step('set equality');
    if (!b.has(item)) return false;
  }
  return true;
}
function __kind(value) {
  if (value === null) return 'none';
  if (__decimalValues.has(value)) return 'decimal';
  if (Array.isArray(value)) return 'list';
  if (value instanceof Map) return 'dict';
  if (value instanceof __GuestSet) return 'set';
  const immutable = __immutableSequences.get(value);
  if (immutable) return immutable.kind;
  const kinds = {bigint: 'int', number: 'float', boolean: 'bool', string: 'string', function: 'function'};
  return kinds[typeof value] || 'object';
}
function __containsRange(record, item) {
  if (typeof item === 'boolean' || Number.isInteger(item)) item = BigInt(item);
  if (typeof item !== 'bigint') return false;
  const start = record.get('start'), stop = record.get('stop'), step = record.get('step');
  if (step > 0n ? item < start || item >= stop : item > start || item <= stop) return false;
  return (item - start) % step === 0n;
}
function __textLength(text, loc) {
  let length = 0;
  for (const point of text) {
    if (length++ % __keyBytesPerStep === 0) __step(loc);
  }
  return length;
}
function __chargeByteSearch(values) {
  for (let i = 0; i < values.length; i += __keyBytesPerStep) __step('Bytes membership');
}
function __searchOctets(values) {
  const bytes = Buffer.alloc(values.length);
  for (let i = 0; i < values.length; ++i) bytes[i] = Number(values[i]);
  return bytes;
}
const __contains = __stdlibFunction((value, item) => {
  const nominal = __nominalValues.get(value);
  if (nominal?.kind === 'range') return __containsRange(nominal.record, item);
  if (value instanceof Map || value instanceof __GuestSet) return __collectionHas(value, item);
  if (typeof value === 'string') {
    if (typeof item !== 'string') throw new TypeError('String membership requires a String');
    __textLength(value, 'String membership');
    __textLength(item, 'String membership');
    return value.includes(item);
  }
  const source = __immutableSequences.get(value);
  if (source?.kind === 'bytes') {
    const needle = __immutableSequences.get(item);
    if (needle?.kind === 'bytes') {
      __chargeByteSearch(needle.items);
      __chargeByteSearch(source.items);
      if (!needle.items.length) return true;
      if (needle.items.length > source.items.length) return false;
      return __searchOctets(source.items).includes(__searchOctets(needle.items));
    }
    if (typeof item === 'boolean') item = BigInt(item);
    if (typeof item !== 'bigint') throw new TypeError('Bytes membership requires a byte or Bytes');
    const byte = __checkedByte(item);
    __chargeByteSearch(source.items);
    return source.items.includes(byte);
  }
  for (const candidate of __iterate(value, 'contains')) {
    __step('contains');
    // Container equality permits Bool/number pairs, unlike scalar equality.
    const match = typeof candidate === typeof item
      ? __binary('==', candidate, item)
      : __equal(candidate, item);
    if (match) return true;
  }
  return false;
}, 2);
const __length = __stdlibFunction(value => {
  const nominal = __nominalValues.get(value);
  if (nominal?.kind === 'range') return nominal.length;
  if (typeof value === 'string') return BigInt(__textLength(value, 'length'));
  value = __immutableSequences.get(value)?.items ?? value;
  if (Array.isArray(value)) return BigInt(value.length);
  if (value instanceof Map || value instanceof __GuestSet) return BigInt(value.size);
  throw new TypeError('length requires a string or collection');
}, 1);
const __absoluteValue = __stdlibFunction(value => {
  if (typeof value === 'bigint') {
    // __neg checks the active integer ceiling even for a positive operand.
    const opposite = __neg(value);
    return value < 0n ? opposite : value;
  }
  if (typeof value === 'number') return Math.abs(value);
  const decimal = __decimalValues.get(value);
  if (decimal) return decimal.coefficient < 0n ? __neg(value) : value;
  throw new TypeError('abs requires Int, Float or Decimal');
}, 1);
function __extreme(op, values) {
  let best = values[0];
  for (let i = 1; i < values.length; i++) {
    __step('extremum comparison');
    if (__binary(op, values[i], best)) best = values[i];
  }
  return best;
}
const __minimum = __stdlibFunction((...values) => __extreme('<', values), 1, Infinity);
const __maximum = __stdlibFunction((...values) => __extreme('>', values), 1, Infinity);
const __builtinGet = __stdlibFunction((value, key) => __get(value, key, 'get'), 2);
const __pop = __stdlibFunction(list => {
  if (!Array.isArray(list)) throw new TypeError('pop requires a list');
  return list.length ? list.pop() : null;
}, 1);
const __push = __stdlibFunction((list, value) => {
  if (!Array.isArray(list)) throw new TypeError('push requires a list');
  if (list.length >= __sequenceLimit) throw new RangeError('JS sequence resource limit exceeded');
  const contract = __contracts.get(list);
  const append = () => list.push(value);
  if (contract) __bindValues([[value, contract[1]]], 'push', append);
  else append();
  return BigInt(list.length);
}, 2);
function __transform(fn, values, collect, reserveResult = true) {
  if (typeof fn !== 'function') throw new TypeError('Expected a callable');
  for (const item of __collectionSnapshot(values, reserveResult)) {
    __step('collection transform');
    collect(__call(fn, [item], 'collection callback'), item);
  }
}
function __collectionSnapshot(values, reserveResult = true, transform = null) {
  const input = __sequence(values);
  const size = input.size ?? input.length;
  if (size > __sequenceLimit) throw new RangeError('JS sequence resource limit exceeded');
  if (reserveResult) __reserveSequenceUnits(size);
  const snapshot = [];
  for (const value of input) {
    __step('collection snapshot');
    if (snapshot.length === size) throw new RangeError('Collection size changed while taking a snapshot');
    snapshot.push(transform === null ? value : transform(value));
  }
  if (snapshot.length !== size) throw new RangeError('Collection size changed while taking a snapshot');
  return snapshot;
}
function __stableSort(values, reverse = false, key = null) {
  if (typeof reverse !== 'boolean') throw new TypeError('reverse must be a Bool');
  if (key !== null && typeof key !== 'function') throw new TypeError('Expected a callable');
  let items = __collectionSnapshot(values);
  const size = items.length;
  let keys = items;
  if (key !== null) {
    keys = [];
    for (const item of items) {
      __step('sort key');
      keys.push(__call(key, [item], 'sort key'));
    }
  }
  if (size < 2) return items;
  let buffer = new Array(size);
  let keyBuffer = key === null ? buffer : new Array(size);
  for (let width = 1; width < size; width *= 2) {
    for (let start = 0; start < size; start += 2 * width) {
      const middle = Math.min(start + width, size);
      const end = Math.min(middle + width, size);
      let left = start, right = middle;
      for (let target = start; target < end; target++) {
        __step('sort merge');
        let takeRight = left === middle;
        if (!takeRight && right < end) {
          __step('sort comparison');
          const a = keys[reverse ? left : right], b = keys[reverse ? right : left];
          // Collection ordering preserves the existing nested Bool/Int semantics.
          takeRight = __binary('<', typeof a === 'boolean' ? BigInt(a) : a,
                                    typeof b === 'boolean' ? BigInt(b) : b);
        }
        const index = takeRight ? right++ : left++;
        buffer[target] = items[index];
        if (key !== null) keyBuffer[target] = keys[index];
      }
    }
    [items, buffer] = [buffer, items];
    [keys, keyBuffer] = [keyBuffer, keys];
  }
  return items;
}
function __flatten(values) {
  const root = __sequence(values);
  const active = new Set([root]);
  const stack = [[root, root[Symbol.iterator]()]];
  const result = [];
  let remaining = __sequenceLimit;
  while (stack.length) {
    const [parent, items] = stack[stack.length - 1];
    const {value, done} = items.next();
    if (done) {
      active.delete(parent);
      stack.pop();
      continue;
    }
    __step('flatten');
    if (!remaining--) throw new RangeError('Flatten traversal limit exceeded');
    const immutable = __immutableSequences.get(value);
    const nested = immutable?.kind === 'tuple' ? immutable.items : value;
    if (Array.isArray(nested)) {
      if (active.has(nested)) throw new TypeError('Cannot flatten a cyclic sequence');
      active.add(nested);
      stack.push([nested, nested[Symbol.iterator]()]);
    } else {
      __reserveSequenceUnits(1);
      result.push(value);
    }
  }
  return result;
}
function __zip(...values) {
  if (!values.length) return [];
  const inputs = values.map(__sequence);
  let rows = Infinity;
  for (const items of inputs) rows = Math.min(rows, items.size ?? items.length);
  if (rows > Math.floor(__sequenceLimit / inputs.length)) throw new RangeError('Zip cell limit exceeded');
  __reserveSequenceUnits(rows * (1 + inputs.length));
  const cursors = inputs.map(items => items[Symbol.iterator]());
  const result = [];
  for (let index = 0; index < rows; index++) {
    const row = [];
    for (const cursor of cursors) {
      __step('zip');
      row.push(cursor.next().value);
    }
    result.push(__immutable('tuple', row));
  }
  return result;
}
function __distinct(values, loc, keyOf) {
  const first = new Map();
  for (const item of values) {
    __step(loc);
    const key = keyOf(item);
    if (first.has(key)) continue;
    if (first.size >= __sequenceLimit) throw new RangeError('JS sequence resource limit exceeded');
    __reserveSequenceUnits(1);
    first.set(key, item);
  }
  return first;
}
function __makeSet(values, loc) {
  const keyOf = __collectionKeys();
  return new __GuestSet(keyOf, __distinct(values, loc, keyOf));
}
function __collectionHas(value, key) {
  if (value instanceof __GuestSet || value instanceof __GuestDictionary) return value.has(key);
  // Standard-library namespaces use a native Map with string keys. Check
  // the probe even for a miss, without creating a persistent index.
  const mapping = __mapping(value);
  __collectionKeys()(key, false);
  return mapping.has(key);
}
function __setOperation(left, right, op) {
  if (!(left instanceof __GuestSet) || !(right instanceof __GuestSet)) throw new TypeError('Set operations require ordered set values');
  function* selected() {
    if (op === 'union') {
      yield* left;
      yield* right;
      return;
    }
    for (const item of left) {
      __step(op);
      if (right.has(item) === (op === 'intersection')) yield item;
    }
  }
  return __makeSet(selected(), op);
}
function __mergeMaps(source, additions, overwrite) {
  if (typeof overwrite !== 'boolean') throw new TypeError('overwrite must be a Bool');
  const result = new __GuestDictionary();
  for (const entries of [__mapping(source), additions]) {
    for (const [key, value] of entries) {
      __step('dictionary copy');
      if (!overwrite && result.has(key)) throw new TypeError('Duplicate dictionary key' + __keyLabel(key));
      __checkDictionaryEntry(result, key);
      result.set(key, value);
    }
  }
  return result;
}
function __dictionarySnapshot(value, kind) {
  const data = __mapping(value);
  if (data.size > __sequenceLimit) throw new RangeError('JS sequence resource limit exceeded');
  __reserveSequenceUnits(data.size * (kind === 'items' ? 3 : 1));
  if (kind === 'items') return __copySequence(data, kind, pair => __immutable('tuple', pair));
  return __copySequence(kind === 'keys' ? data.keys() : data.values(), kind);
}
function __collections() {
  return new Map([
    ['map', __stdlibFunction((fn, values) => {
      const result = [];
      __transform(fn, values, value => result.push(value));
      return result;
    }, 2)],
    ['filter', __stdlibFunction((fn, values) => {
      const result = [];
      __transform(fn, values, (keep, item) => {
        if (__truth(keep)) {
          __reserveSequenceUnits(1);
          result.push(item);
        }
      }, false);
      return result;
    }, 2)],
    ['reduce', __stdlibFunction((fn, values, ...initial) => {
      if (typeof fn !== 'function') throw new TypeError('Expected a callable');
      let haveValue = initial.length === 1, total = initial[0];
      for (const item of __collectionSnapshot(values, false)) {
        if (haveValue) {
          __step('collection transform');
          total = __call(fn, [total, item], 'collection callback');
        } else { total = item; haveValue = true; }
      }
      if (!haveValue) throw new TypeError('reduce() of empty iterable with no initial value');
      return total;
    }, 2, 3)],
    ['sort', __stdlibFunction(__stableSort, 1, 3)],
    ['unique', __stdlibFunction(values => Array.from(__distinct(__sequence(values), 'unique', __collectionKeys()).values()), 1)],
    ['flatten', __stdlibFunction(__flatten, 1)],
    ['zip', __stdlibFunction(__zip, 0, Infinity)],
    ['dict', __stdlibFunction((pairs = []) => {
      const result = new __GuestDictionary();
      for (const entry of __sequence(pairs)) {
        __step('dict');
        const tuple = __immutableSequences.get(entry);
        const pair = tuple?.kind === 'tuple' ? tuple.items : entry;
        if (!Array.isArray(pair) || pair.length !== 2) throw new TypeError('Expected a key/value pair');
        const key = pair[0];
        if (result.has(key)) throw new TypeError('Duplicate dictionary key' + __keyLabel(key));
        __checkDictionaryEntry(result, key);
        result.set(key, pair[1]);
      }
      return result;
    }, 0, 1)],
    ['keys', __stdlibFunction(value => __dictionarySnapshot(value, 'keys'), 1)],
    ['values', __stdlibFunction(value => __dictionarySnapshot(value, 'values'), 1)],
    ['items', __stdlibFunction(value => __dictionarySnapshot(value, 'items'), 1)],
    ['has', __stdlibFunction(__collectionHas, 2)],
    ['with_item', __stdlibFunction((value, key, item) => __mergeMaps(value, [[key, item]], true), 3)],
    ['merge', __stdlibFunction((left, right, overwrite = false) => __mergeMaps(left, __mapping(right), overwrite), 2, 3)],
    ['tuple', __stdlibFunction((values = []) => __immutable('tuple', __collectionSnapshot(values)), 0, 1)],
    ['set', __stdlibFunction((values = []) => __makeSet(__sequence(values), 'set'), 0, 1)],
    ['set_union', __stdlibFunction((left, right) => __setOperation(left, right, 'union'), 2)],
    ['set_intersection', __stdlibFunction((left, right) => __setOperation(left, right, 'intersection'), 2)],
    ['set_difference', __stdlibFunction((left, right) => __setOperation(left, right, 'difference'), 2)],
    ['bytes', __stdlibFunction((values = []) => __immutable('bytes', __collectionSnapshot(values, true, __checkedByte)), 0, 1)],
    ['encode_utf8', __stdlibFunction(__encodeUtf8, 1)],
    ['decode_utf8', __stdlibFunction(__decodeUtf8, 1)],
    ['to_list', __stdlibFunction(values => __collectionSnapshot(values), 1)],
    ['kind', __stdlibFunction(__kind, 1)],
    ['group_by', __stdlibFunction((fn, values) => {
      const result = new __GuestDictionary();
      __transform(fn, values, (key, value) => {
        if (!result.has(key)) {
          __checkDictionaryEntry(result, key);
          result.set(key, []);
        }
        result.get(key).push(value);
      });
      return result;
    }, 2)],
    ['sum', __stdlibFunction(values => {
      let total = 0n;
      for (const value of __sequence(values)) {
        __step('sum');
        if (typeof value !== 'bigint' && !(typeof value === 'number' && Number.isFinite(value))) {
          throw new TypeError('sum requires finite Int or Float values');
        }
        total = __binary('+', total, value);
        if (typeof total === 'number' && !Number.isFinite(total)) throw new RangeError('sum produced a non-finite result');
      }
      return total;
    }, 1)],
  ]);
}
function __encodeJson(value/*__YAML_ARG__*/) {
  let remaining = __jsonMaxNodes, contentLeft = __jsonContentLimit;
  let wire = __jsonWireLimit;
  const active = new Set();
  function reserve(bytes) {
    wire -= bytes;
    if (wire < 0) throw new RangeError('JSON request exceeds the Node transport limit');
  }
  function content(length) {
    contentLeft -= length;
    if (contentLeft < 0) throw new RangeError('JSON text exceeds the 1 MiB limit');
  }
  function text(value) {
    if (typeof value !== 'string') throw new TypeError('JSON object keys must be strings');
    content(value.length);
    // One UTF-16 unit can become a six-byte JSON escape. Reserve before encoding it.
    reserve(6 * value.length + 2);
    let scanned = 0;
    for (const char of value) {
      if ((scanned++ & 255) === 0) __step('JSON text');
      const code = char.codePointAt(0);
      if (code >= 0xd800 && code <= 0xdfff) throw new TypeError('JSON contains an invalid Unicode scalar');
    }
    return value;
  }
  function visit(item, depth) {
    if (--remaining < 0 || depth > __jsonMaxDepth) throw new RangeError('JSON value exceeds the Node depth or size limit');
    __step('JSON value');
    reserve(32);  // Tag, delimiters, and separators for this value.
    if (item === null || typeof item === 'boolean') return item;
    if (typeof item === 'string') return text(item);
    if (typeof item === 'bigint') {
      if (item <= -__jsonIntegerLimit || item >= __jsonIntegerLimit) {
        throw new RangeError('JSON integer exceeds the Node digit limit');
      }
      const digits = String(item);
      content(digits.length);
      reserve(digits.length + 2);
      return ['int', digits];
    }
    if (typeof item === 'number' && Number.isFinite(item)) {
      const number = Object.is(item, -0) ? '-0' : String(item);
      reserve(number.length + 2);
      return ['float', number];
    }
    const tuple = __immutableSequences.get(item);
/*__YAML_TUPLE__*/    const items = tuple?.kind === 'tuple' ? tuple.items : item;
    const list = Array.isArray(items);
    if (!list && !(item instanceof Map)) throw new TypeError('Expected a JSON value');
    if (active.has(item)) throw new TypeError('Cyclic JSON values are unsupported');
    active.add(item);
    const result = list ? ['list', items.map(value => visit(value, depth + 1))]
      : ['dict', Array.from(item, ([key, value]) => [text(key), visit(value, depth + 1)])];
    active.delete(item);
    return result;
  }
  return visit(value, 0);
}
function __decodeJson(value) {
  if (value === null || typeof value === 'boolean' || typeof value === 'string') return value;
  if (!Array.isArray(value) || value.length !== 2) throw new Error('Invalid JSON reply');
  const [tag, payload] = value;
  if (tag === 'int' && typeof payload === 'string' && /^-?(?:0|[1-9][0-9]*)$/.test(payload)) {
    if (payload.length - (payload.startsWith('-') ? 1 : 0) <= __jsonIntegerDigits) {
      return BigInt(payload);
    }
  }
  if (tag === 'float' && typeof payload === 'string' &&
      /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$/.test(payload)) {
    const number = Number(payload);
    if (Number.isFinite(number)) return number;
  }
  if (tag === 'list' && Array.isArray(payload)) return payload.map(__decodeJson);
  if (tag === 'dict' && Array.isArray(payload)) {
    const result = new __GuestDictionary();
    for (const entry of payload) {
      if (!Array.isArray(entry) || entry.length !== 2 || typeof entry[0] !== 'string' || result.has(entry[0])) {
        throw new Error('Invalid JSON dictionary reply');
      }
      result.set(entry[0], __decodeJson(entry[1]));
    }
    return result;
  }
  throw new Error('Invalid JSON reply');
}
function __jsonInput(value) {
  // Match the reference decoder's preflight before charging any scan steps.
  if (typeof value !== 'string') throw new TypeError('Expected a String');
  __checkTextSize(value.length);
  if (/[\ud800-\udfff]/u.test(value)) throw new TypeError('Text contains an invalid Unicode scalar');
  __checkTextSize(Buffer.byteLength(value, 'utf8'));
  __textSize(value);
}
function __jsonDocument(value) {
  // Account from the actual decoded reply, outside the broker's protocol catch.
  let units = 0, nodes = 0;
  function visit(item, depth) {
    if (++nodes > __jsonMaxNodes || depth > __jsonMaxDepth) __failTerminal('Invalid JSON document reply');
    if (typeof item === 'string') {
      if (/[\ud800-\udfff]/u.test(item)) __failTerminal('Invalid JSON text reply');
      units += item.length;
    } else if (Array.isArray(item)) {
      units += item.length;
      for (const member of item) visit(member, depth + 1);
    } else if (item instanceof Map) {
      units += item.size * 2;
      for (const [key, member] of item) {
        if (/[\ud800-\udfff]/u.test(key)) __failTerminal('Invalid JSON key reply');
        units += key.length;
        visit(member, depth + 1);
      }
    }
  }
  visit(value, 0);
  if (units > __jsonMaxResultUnits) __failTerminal('Oversize JSON document reply');
  __reserveSequenceUnits(units);
  for (let i = 0; i < nodes; i++) __step('JSON value');
  return value;
}
function __json() {
  return new Map([
    ['parse', __stdlibFunction(value => {
      __jsonInput(value);
      return __jsonDocument(__broker('json-parse', {
        value, result_units: __resultUnitLimit(__jsonMaxResultUnits)
      }));
    }, 1)],
    ['parse_checked', __stdlibFunction((value, schema) => {
      __jsonInput(value);
      __jsonInput(schema);
      return __jsonDocument(__broker('json-parse-checked', {
        value, schema, result_units: __resultUnitLimit(__jsonMaxResultUnits)
      }));
    }, 2)],
    ['stringify', __stdlibFunction(value => {
      const text = __broker('json-stringify', {
        value: __encodeJson(value), result_units: __resultUnitLimit(__jsonMaxResultUnits)
      });
      if (text.length > __jsonTextLimit || /[^\x20-\x7e]/.test(text)) __failTerminal('Invalid JSON output reply');
      __reserveSequenceUnits(text.length);
      return text;
    }, 1)],
    ['get', __stdlibFunction((value, key, fallback = null) => {
      const mapping = __mapping(value);
      __stringKey(key, 'json.get');
      return mapping.has(key) ? mapping.get(key) : fallback;
    }, 2, 3)],
    ['set', __stdlibFunction((value, key, item) => {
      __set(item, __mapping(value), __stringKey(key, 'json.set'), 'json.set');
      return value;
    }, 3)],
  ]);
}
function __readInput(op, fields) {
  if (__pure) throw new Error('Input effects are not allowed in a pure module');
  return __broker(op, fields);
}
function __inputPath(path) {
  if (typeof path !== 'string' || Buffer.byteLength(path, 'utf8') > 4096) {
    throw new TypeError('Expected a relative file path');
  }
  return path;
}
function __readInputFile(op, path, limit) {
  __inputPath(path);
  if (typeof limit !== 'bigint' || limit < 0n || limit > BigInt(__inputLimit)) {
    throw new RangeError('File read limit must be an integer from 0 to 1048576');
  }
  return __readInput(op, {value: path, limit: Number(limit)});
}
function __files() {
  return new Map([['read_file', __stdlibFunction((path, limit = BigInt(__inputLimit)) =>
    __readInputFile('read-file', path, limit), 1, 2)],
  ['read_bytes', __stdlibFunction((path, limit = BigInt(__inputLimit)) => {
    const hex = __readInputFile('read-bytes', path, limit);
    if (hex.length > 2 * Number(limit)) __failTerminal('Binary file exceeds its requested read limit');
    const buffer = Buffer.from(hex, 'hex');
    const bytes = new Array(buffer.length);
    for (let index = 0; index < buffer.length; index++) {
      if ((index & 255) === 0) __step('binary file input');
      bytes[index] = BigInt(buffer[index]);
    }
    return __immutable('bytes', bytes);
  }, 1, 2)],
  ['write_file_atomic', __stdlibFunction((path, text) => {
    if (__pure) throw new Error('Output effects are not allowed in a pure module');
    if (typeof path !== 'string' || Buffer.byteLength(path, 'utf8') > 4096 ||
        typeof text !== 'string' || Buffer.byteLength(text, 'utf8') > __inputLimit) {
      throw new TypeError('File output requires a relative path and bounded text');
    }
    return __broker('write-file', {value: path, text});
  }, 2)],
  ['write_bytes_atomic', __stdlibFunction((path, data) => {
    if (__pure) throw new Error('Output effects are not allowed in a pure module');
    __inputPath(path);
    const record = __immutableSequences.get(data);
    if (record?.kind !== 'bytes' || record.items.length > __inputLimit) {
      throw new TypeError('Expected Bytes of at most 1 MiB');
    }
    const buffer = Buffer.alloc(record.items.length);
    for (let index = 0; index < buffer.length; index++) {
      if ((index & 255) === 0) __step('binary file output');
      buffer[index] = Number(record.items[index]);
    }
    return __broker('write-bytes', {value: path, hex: buffer.toString('hex')});
  }, 2)],
  ['exists', __stdlibFunction(path => __readInput('file-exists', {value: __inputPath(path)}), 1)],
  ['list_dir', __stdlibFunction(path => __readInput('list-directory', {value: __inputPath(path)}), 1)],
  ['mkdir', __stdlibFunction(path => {
    if (__pure) throw new Error('Output effects are not allowed in a pure module');
    return __broker('make-directory', {value: __inputPath(path)});
  }, 1)],
  ['remove', __stdlibFunction(path => {
    if (__pure) throw new Error('Output effects are not allowed in a pure module');
    return __broker('remove-entry', {value: __inputPath(path)});
  }, 1)]]);
}
function __environment() {
  return new Map([['get', __stdlibFunction((key, fallback = '') => {
    if (typeof key !== 'string' || key.length > 256 ||
        typeof fallback !== 'string' || Buffer.byteLength(fallback, 'utf8') > __inputLimit) {
      throw new TypeError('Expected an environment key and a bounded text fallback');
    }
    return __readInput('read-env', {value: key, fallback});
  }, 1, 2)]]);
}
function __checkTextSize(size) {
  if (size > __textMaxBytes) throw new RangeError('Text exceeds the UTF-8 byte limit');
  return size;
}
function __textSize(value) {
  if (typeof value !== 'string') throw new TypeError('Expected a String');
  __checkTextSize(value.length);
  // Test well-formedness and charge bounded chunks of input to the host.
  let size = 0, scanned = 0;
  for (const point of value) {
    if ((scanned++ & 255) === 0) __step('text input');
    const code = point.codePointAt(0);
    if (code >= 0xd800 && code <= 0xdfff) throw new TypeError('Text contains an invalid Unicode scalar');
    size = __checkTextSize(size + (code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4));
  }
  return size;
}
function __splitCount(value, separator, count) {
  if (separator.length === 0) throw new TypeError('Expected a nonempty text separator');
  if (typeof count !== 'bigint' || count < 0n || count > BigInt(__textMaxBytes)) {
    throw new RangeError('Expected a text count from 0 to 1048576');
  }
  const limit = Number(count);
  let start = 0, matches = 0;
  while (matches < limit) {
    const next = value.indexOf(separator, start);
    if (next === -1) break;
    if (matches === __textMaxParts - 1) throw new RangeError('Text exceeds the part limit');
    __step('text split');
    ++matches;
    start = next + separator.length;
  }
  return matches;
}
function __splitPieces(value, separator, matches) {
  const parts = [];
  let start = 0;
  for (let i = 0; i < matches; ++i) {
    const next = value.indexOf(separator, start);
    parts.push(value.slice(start, next));
    start = next + separator.length;
  }
  parts.push(value.slice(start));
  return parts;
}
function __splitText(value, separator, count = BigInt(__textMaxBytes)) {
  __textSize(value);
  __textSize(separator);
  const matches = __splitCount(value, separator, count);
  __reserveSequenceUnits(matches + 1 + value.length - separator.length * matches);
  return __splitPieces(value, separator, matches);
}
function* __wordSpans(value) {
  let start = -1;
  for (let i = 0; i < value.length; ++i) {
    // All whitespace recognized by the reference builtin is in the BMP.
    if (__splitWhitespace.has(value[i])) {
      if (start >= 0) yield [start, i];
      start = -1;
    } else if (start < 0) start = i;
  }
  if (start >= 0) yield [start, value.length];
}
const __splitFields = __stdlibFunction((value, separator = null) => {
  if (separator !== null) return __splitText(value, separator);
  __textSize(value);
  let fields = 0, retained = 0;
  for (const [start, end] of __wordSpans(value)) {
    if (fields === __textMaxParts) throw new RangeError('Text exceeds the part limit');
    __step('split fields');
    ++fields;
    retained += end - start;
  }
  __reserveSequenceUnits(fields + retained);
  return Array.from(__wordSpans(value), ([start, end]) => value.slice(start, end));
}, 1, 2);
function __joinText(parts, separator) {
  if (!Array.isArray(parts)) throw new TypeError('Expected a list of Strings');
  if (parts.length > __textMaxParts) throw new RangeError('Text exceeds the part limit');
  const gaps = Math.max(parts.length - 1, 0);
  let size = __checkTextSize(__textSize(separator) * gaps);
  let units = separator.length * gaps;
  for (const part of parts) {
    __step('text join');
    size = __checkTextSize(size + __textSize(part));
    units += part.length;
  }
  __reserveSequenceUnits(units);
  return parts.join(separator);
}
function __findText(value, needle) {
  __textSize(value);
  __textSize(needle);
  const offset = value.indexOf(needle);
  if (offset === -1) return -1n;
  // The public index counts Unicode scalars. indexOf counts UTF-16 units.
  let index = 0, units = 0;
  for (const point of value) {
    if (units === offset) break;
    units += point.length;
    index++;
  }
  return BigInt(index);
}
function __trimText(value) {
  __textSize(value);
  let start = 0, end = value.length;
  while (start < end && __textWhitespace.has(value[start])) start++;
  while (end > start && __textWhitespace.has(value[end - 1])) end--;
  __reserveSequenceUnits(end - start);
  return value.slice(start, end);
}
function __resultUnitLimit(cap) {
  // Clamp to the operation's maximum before converting the 64-bit budget.
  return __sequenceUnitsLeft < BigInt(cap) ? Number(__sequenceUnitsLeft) : cap;
}
function __unicodeResultLimit() {
  return __resultUnitLimit(__textMaxBytes + __textMaxParts);
}
function __textModule() {
  return new Map([
    ['split', __stdlibFunction(__splitText, 2, 3)],
    ['join', __stdlibFunction(__joinText, 2)],
    ['replace', __stdlibFunction((value, needle, replacement, count = BigInt(__textMaxBytes)) => {
      const size = __textSize(value), before = __textSize(needle), after = __textSize(replacement);
      const matches = __splitCount(value, needle, count);
      __checkTextSize(size + matches * (after - before));
      __reserveSequenceUnits(value.length + matches * (replacement.length - needle.length));
      return __splitPieces(value, needle, matches).join(replacement);
    }, 3, 4)],
    ['find', __stdlibFunction(__findText, 2)],
    ['starts_with', __stdlibFunction((value, prefix) => {
      __textSize(value);
      __textSize(prefix);
      return value.startsWith(prefix);
    }, 2)],
    ['ends_with', __stdlibFunction((value, suffix) => {
      __textSize(value);
      __textSize(suffix);
      return value.endsWith(suffix);
    }, 2)],
    ['trim', __stdlibFunction(__trimText, 1)],
    ['normalize', __stdlibFunction((value, form = 'NFC') => {
      __textSize(value);
      if (!__normalizationForms.includes(form)) {
        throw new TypeError('Expected a Unicode normalization form (NFC, NFD, NFKC, NFKD)');
      }
      const normalized = __broker('normalize-text', {value, form, result_units: __unicodeResultLimit()});
      __textSize(normalized);
      __reserveSequenceUnits(normalized.length);
      return normalized;
    }, 1, 2)],
  ]);
}

const __stdlib = new Map([
  ['thirst::decimal', __decimalModule],
  ['thirst::time', __timeModule],
  ['thirst::text', __textModule],
  ['thirst::path', __pathModule],
  ['thirst::collections', __collections], ['thirst::json', __json],
  ['thirst::fs', __files], ['thirst::env', __environment],
]);
function __importStdlib(module) {
  if (!__stdlib.has(module)) throw new Error('Unsupported standard-library import');
  __broker('import', {module});
  return __stdlib.get(module)();
}
"""
)


# Register only when compiled source imports the reservoir namespace.
RESERVOIR_RUNTIME = r"""
function __reservoirModule() {
  return new Map([
    ['size', __stdlibFunction(list => {
      if (!Array.isArray(list)) throw new TypeError('reservoir.size requires a list');
      return BigInt(list.length);
    }, 1)],
    ['push', __push],
    ['pop', __pop],
    ['get', __stdlibFunction((list, index) => {
      if (!Array.isArray(list) || typeof index !== 'bigint') {
        throw new TypeError('reservoir.get requires a list and integer index');
      }
      return index >= 0n && index < BigInt(list.length) ? list[Number(index)] : null;
    }, 2)],
    ['flood', __stdlibFunction((list, value) => {
      __push(list, value);
      return list;
    }, 2)],
  ]);
}
""" + f"__stdlib.set({json.dumps(RESERVOIR_MODULE)}, __reservoirModule);\n"


FILE_CHUNK_RUNTIME = (
    f"\nconst __fileChunkMaxOffset = {FILE_CHUNK_MAX_OFFSET}n;\n"
    f"const __fileChunkStep = {FILE_CHUNK_BYTES_PER_STEP};\n" + r"""
function __fileChunks() {
  return new Map([['read', __stdlibFunction((path, offset, limit) => {
    __inputPath(path);
    if (typeof offset !== 'bigint' || offset < 0n || offset > __fileChunkMaxOffset) {
      throw new RangeError('File chunk offset is outside the supported Int range');
    }
    if (typeof limit !== 'bigint' || limit < 1n || limit > BigInt(__inputLimit)) {
      throw new RangeError('File chunk limit must be an Int from 1 to 1048576');
    }
    const hex = __readInput('read-file-chunk', {value: path, offset: String(offset), limit: Number(limit)});
    if (hex.length > 2 * Number(limit)) __failTerminal('File chunk exceeds its requested read limit');
    const buffer = Buffer.from(hex, 'hex');
    const bytes = new Array(buffer.length);
    for (let index = 0; index < buffer.length; index++) {
      if (index % __fileChunkStep === 0) __step('binary file chunk');
      bytes[index] = BigInt(buffer[index]);
    }
    return __immutable('bytes', bytes);
  }, 3)]]);
}
""" + f"__stdlib.set({json.dumps(FILE_CHUNKS_MODULE)}, __fileChunks);\n"
)


# Range registration is emitted only for programs with a range import.
RANGE_TAG = "Range@stdlib"
RANGE_ITERATION = """  const bounds = __nominalValues.get(value);
  if (bounds?.tag === __rangeTag) {
    const {start, stop, step} = __rangeBounds(bounds.record);
    for (let next = start; step > 0n ? next < stop : next > stop; next += step) {
      yield next;
    }
    return;
  }
"""
RANGE_RUNTIME = (
    f"\nconst __rangeTag = {json.dumps(RANGE_TAG)};\n"
    f"const __rangeLimit = 1n << {RANGE_INTEGER_BITS}n;\n"
    r"""
function __rangeBounds(record) {
  return {start: record.get('start'), stop: record.get('stop'), step: record.get('step')};
}
function __sliceRange(value, first, last, stride) {
  if (first === 0n && last === this.length && stride === 1n) return value;
  const {start, stop, step} = __rangeBounds(this.record);
  const endpoint = position => position === this.length ? stop : start + position * step;
  return __makeRange(endpoint(first), endpoint(last), step * stride);
}
function __makeRange(start, stop, step = 1n) {
  const values = [start, stop, step];
  if (values.some(value => typeof value !== 'bigint')) {
    throw new TypeError('Range requires Int bounds and step');
  }
  if (values.some(value => value <= -__rangeLimit || value >= __rangeLimit)) {
    throw new RangeError('Range integer exceeds the 4096-bit limit');
  }
  if (step === 0n) throw new RangeError('Range step cannot be zero');
  const value = Object.freeze(Object.create(null));
  const record = new Map([['start', start], ['stop', stop], ['step', step]]);
  const distance = step > 0n ? stop - start : start - stop;
  const width = step > 0n ? step : -step;
  const length = distance <= 0n ? 0n : 1n + (distance - 1n) / width;
  __nominalValues.set(value, {
    kind: 'range', name: 'Range', tag: __rangeTag, schema: new Map(), record,
    length, slice: __sliceRange,
  });
  return value;
}
"""
    + f"__stdlib.set({json.dumps(RANGE_MODULE)}, "
    + "() => new Map([['between', __stdlibFunction(__makeRange, 2, 3)]]));\n"
)
