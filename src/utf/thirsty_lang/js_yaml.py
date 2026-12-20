"""Conditional Node bindings for the existing YAML 1.2 subset."""

REPLY_OPS = "op === 'yaml-parse' || op === 'yaml-dump' || "
REPLY_TYPES = r"""
      if (op === 'yaml-parse') return __decodeJson(value);
      if (op === 'yaml-dump') {
        if (typeof value !== 'string' || /[\ud800-\udfff]/u.test(value) ||
            Buffer.byteLength(value, 'utf8') > __textMaxBytes) throw new Error('Invalid YAML text');
        return value;
      }
"""
TUPLE_CHECK = "    if (yaml && tuple?.kind === 'tuple') throw new TypeError('Unsupported YAML tuple');\n"
RUNTIME = r"""
__stdlib.set('thirst::yaml', () => new Map([
  ['parse', __stdlibFunction(value => {
    __jsonInput(value);
    return __jsonDocument(__broker('yaml-parse', {
      value, result_units: __resultUnitLimit(__jsonMaxResultUnits)
    }));
  }, 1)],
  ['dump', __stdlibFunction(value => {
    const text = __broker('yaml-dump', {
      value: __encodeJson(value, true), result_units: __resultUnitLimit(__jsonMaxResultUnits)
    });
    __reserveSequenceUnits(text.length);
    return text;
  }, 1)],
]));
"""
