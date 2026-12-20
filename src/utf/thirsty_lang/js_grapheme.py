"""Optional verified Node runtime for Unicode grapheme operations."""

import json

from utf.thirsty_lang._grapheme_data import UNICODE_VERSION
from utf.thirsty_lang.grapheme_tools import COUNT_OP, MODULE, SLICE_OP, SPLIT_OP

REPLY_OPS = "".join(
    f"op === {json.dumps(op)} || " for op in (SPLIT_OP, COUNT_OP, SLICE_OP)
)
REPLY_TYPES = """\
      if (op === 'grapheme-split') {
        if (!Array.isArray(value) || value.length > __textMaxParts ||
            value.some(part => typeof part !== 'string' || part.length === 0)) {
          throw new Error('Invalid grapheme split reply');
        }
        return value;
      }
      if (op === 'grapheme-slice') {
        if (!Array.isArray(value) || value.length !== 2 ||
            !value.every(Number.isSafeInteger) || value[0] < 0 ||
            value[0] > value[1] || value[1] > __textMaxBytes) {
          throw new Error('Invalid grapheme slice reply');
        }
        return value;
      }
      if (op === 'grapheme-count') {
        if (!Number.isSafeInteger(value) || value < 0 || value > __textMaxBytes) {
          throw new Error('Invalid grapheme count reply');
        }
        return BigInt(value);
      }
"""
RUNTIME = """\
// JSON and graphemes both reject invalid UTF-8 input before charging scan steps.
const __graphemeInput = __jsonInput;
function __graphemePosition(position) {
  if (typeof position !== 'bigint') throw new TypeError('Grapheme slice positions must be Int values');
  const limit = BigInt(__textMaxBytes);
  return Number(position < -limit ? -limit : position > limit ? limit : position);
}
function __graphemeSlice(value, offsets) {
  const [first, last] = offsets;
  if (last > value.length) __failTerminal('Invalid grapheme slice reply');
  for (const offset of offsets) {
    const next = value.charCodeAt(offset);
    if (next >= 0xdc00 && next <= 0xdfff) __failTerminal('Invalid grapheme slice reply');
  }
  __reserveSequenceUnits(last - first);
  return value.slice(first, last);
}
__stdlib.set(__GRAPHEME_MODULE__, () => {
  const members = new Map([
  ['split', __stdlibFunction(value => {
    __graphemeInput(value);
    const parts = __broker('grapheme-split', {value, grapheme_version: __UCD_VERSION__, result_units: __unicodeResultLimit()});
    let offset = 0;
    for (const part of parts) {
      if (!value.startsWith(part, offset)) __failTerminal('Invalid grapheme split reply');
      offset += part.length;
      const next = value.charCodeAt(offset);
      if (next >= 0xdc00 && next <= 0xdfff) __failTerminal('Invalid grapheme split reply');
    }
    if (offset !== value.length) __failTerminal('Invalid grapheme split reply');
    __reserveSequenceUnits(value.length + parts.length);
    return parts;
  }, 1)],
  ['count', __stdlibFunction(value => {
    __graphemeInput(value);
    const count = __broker('grapheme-count', {value, grapheme_version: __UCD_VERSION__});
    if (count > BigInt(value.length)) __failTerminal('Invalid grapheme count reply');
    return count;
  }, 1)],
  ['slice', __stdlibFunction((value, start, stop) => {
    start = __graphemePosition(start);
    stop = __graphemePosition(stop);
    __graphemeInput(value);
    if (start < 0 || stop < 0) {
      let scanned = 0;
      for (const _ of value) if ((scanned++ & 255) === 0) __step('grapheme count');
    }
    const offsets = __broker('grapheme-slice', {
      value, start, stop, grapheme_version: __UCD_VERSION__, result_units: __unicodeResultLimit(),
    });
    return __graphemeSlice(value, offsets);
  }, 3)],
  ]);
  if (typeof __callableSignatures !== 'undefined') {
    __callableSignatures.set(members.get('split'), ['Callable', ['Reservoir', 'String'], 'String']);
    __callableSignatures.set(members.get('count'), ['Callable', 'Int', 'String']);
    __callableSignatures.set(members.get('slice'), ['Callable', 'String', 'String', 'Int', 'Int']);
  }
  return members;
});
""".replace("__GRAPHEME_MODULE__", json.dumps(MODULE)).replace(
    "__UCD_VERSION__", json.dumps(UNICODE_VERSION)
)
