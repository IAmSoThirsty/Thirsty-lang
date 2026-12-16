"""Conditional Node bindings for the shared, policy-bound TOML codec."""

from utf.thirsty_lang.toml_codec import MODULE

REPLY_OPS = "op === 'toml-parse' || op === 'toml-dump' || "
REPLY_TYPES = r"""
      if (op === 'toml-parse') return __tomlTable(value);
      if (op === 'toml-dump') {
        if (typeof value !== 'string' || /[\ud800-\udfff]/u.test(value) ||
            Buffer.byteLength(value, 'utf8') > __textMaxBytes) throw new Error('Invalid TOML text');
        return value;
      }
"""
DISPLAY = "  if (nominal.kind === 'toml') return nominal.iso.replace('T', ' ');\n"
NESTED = "    if (nominal?.kind === 'toml' && nested) { emit(nominal.repr); return; }\n"
EQUALITY = "  if (left.kind === 'toml') return left.comparison === right.comparison;\n"

RUNTIME = (
    r"""
// The reference codec owns syntax. Dates stay opaque, distinct from guest
// strings and records, even when a table crosses the broker a second time.
function __tomlTable(wire) {
  let left = __jsonMaxNodes;
  function read(value, depth) {
    if (--left < 0 || depth > __jsonMaxDepth) throw new Error('Invalid TOML dimensions');
    if (typeof value === 'boolean' || typeof value === 'string') return value;
    if (!Array.isArray(value) || value.length !== 2) throw new Error('Invalid TOML reply');
    const [tag, data] = value;
    if (tag === 'dict' && Array.isArray(data)) {
      const result = new __GuestDictionary();
      for (const pair of data) {
        if (!Array.isArray(pair) || pair.length !== 2 || typeof pair[0] !== 'string' ||
            result.has(pair[0])) throw new Error('Invalid TOML table');
        result.set(pair[0], read(pair[1], depth + 1));
      }
      return result;
    }
    if (tag === 'list' && Array.isArray(data)) return data.map(v => read(v, depth + 1));
    if (tag === 'date' || tag === 'datetime' || tag === 'time') {
      if (!Array.isArray(data) || data.length !== 3 ||
          !data.every(x => typeof x === 'string' && /^[\x20-\x7e]{1,200}$/.test(x))) {
        throw new Error('Invalid TOML calendar reply');
      }
      const [iso, repr, comparison] = data;
      const result = Object.freeze(Object.create(null));
      __nominalValues.set(result, {kind:'toml', tag:'toml:' + tag, name:tag, iso, repr, comparison});
      return result;
    }
    if (tag === 'float' && data === 'inf') return Infinity;
    if (tag === 'float' && data === '-inf') return -Infinity;
    if (tag === 'float' && data === 'nan') return NaN;
    if (tag === 'float' || tag === 'int') return __decodeJson(value);
    throw new Error('Invalid TOML value');
  }
  const result = read(wire, 0);
  if (!(result instanceof Map)) throw new Error('Invalid TOML root');
  return result;
}
function __tomlWire(root) {
  if (!(root instanceof Map)) throw new TypeError('TOML document must be a mapping');
  let nodes = __jsonMaxNodes, remaining = __textMaxBytes;
  const active = new Set();
  function spend(n) {
    remaining -= n;
    if (remaining < 0) throw new RangeError('TOML exceeds the UTF-8 byte limit');
  }
  function text(value) {
    if (typeof value !== 'string') throw new TypeError('TOML keys must be strings');
    // Reject an invalid field before spending any of its input scan steps.
    __jsonInput(value);
    spend(Buffer.byteLength(value, 'utf8'));
    return value;
  }
  function visit(value, depth) {
    if (--nodes < 0 || depth > __jsonMaxDepth) throw new RangeError('TOML exceeds its depth or node limit');
    __step('TOML value');
    if (typeof value === 'boolean') return value;
    if (typeof value === 'string') return text(value);
    if (typeof value === 'bigint') {
      if (value <= -__jsonIntegerLimit || value >= __jsonIntegerLimit) throw new RangeError('TOML integer exceeds the digit limit');
      const digits = String(value);
      spend(digits.length);
      return ['int', digits];
    }
    if (typeof value === 'number') {
      const literal = Object.is(value, -0) ? '-0' : Number.isNaN(value) ? 'nan'
        : value === Infinity ? 'inf' : value === -Infinity ? '-inf' : String(value);
      return ['float', literal];
    }
    const temporal = __nominalValues.get(value);
    if (temporal?.kind === 'toml') return [temporal.name, temporal.iso];
    if (!Array.isArray(value) && !(value instanceof Map)) throw new TypeError('Unsupported TOML value');
    if (active.has(value)) throw new TypeError('Cyclic TOML value');
    active.add(value);
    const entries = [];
    if (Array.isArray(value)) {
      for (const member of value) entries.push(visit(member, depth + 1));
    } else {
      for (const [k,v] of value) entries.push([text(k), visit(v, depth + 1)]);
    }
    active.delete(value);
    return [Array.isArray(value) ? 'list' : 'dict', entries];
  }
  return visit(root, 0);
}
"""
    + f"__stdlib.set('{MODULE}', () => new Map([\n"
    + r"""
  ['parse', __stdlibFunction(value => {
    __jsonInput(value);
    return __jsonDocument(__broker('toml-parse', {
      value, result_units: __resultUnitLimit(__jsonMaxResultUnits)
    }));
  }, 1)],
  ['dump', __stdlibFunction(value => {
    const text = __broker('toml-dump', {
      value: __tomlWire(value), result_units: __resultUnitLimit(__jsonMaxResultUnits)
    });
    __reserveSequenceUnits(text.length);
    return text;
  }, 1)],
]));
"""
)
