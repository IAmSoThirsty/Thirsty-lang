"""Optional verified Node runtime for Unicode grapheme operations."""

import json

from utf.thirsty_lang._grapheme_data import UNICODE_VERSION
from utf.thirsty_lang.grapheme_tools import COUNT_OP, MODULE, SPLIT_OP

REPLY_OPS = f"op === {json.dumps(SPLIT_OP)} || op === {json.dumps(COUNT_OP)} || "
REPLY_TYPES = """\
      if (op === 'grapheme-split') {
        if (!Array.isArray(value) || value.length > __textMaxParts ||
            value.some(part => typeof part !== 'string' || part.length === 0)) {
          throw new Error('Invalid grapheme split reply');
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
__stdlib.set(__GRAPHEME_MODULE__, () => new Map([
  ['split', __stdlibFunction(value => {
    __textSize(value);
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
    __textSize(value);
    const count = __broker('grapheme-count', {value, grapheme_version: __UCD_VERSION__});
    if (count > BigInt(value.length)) __failTerminal('Invalid grapheme count reply');
    return count;
  }, 1)],
]));
""".replace("__GRAPHEME_MODULE__", json.dumps(MODULE)).replace(
    "__UCD_VERSION__", json.dumps(UNICODE_VERSION)
)
