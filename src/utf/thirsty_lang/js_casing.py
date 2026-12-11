"""Optional verified Node runtime for Unicode casing."""

import json

from utf.thirsty_lang._casing_data import UNICODE_VERSION
from utf.thirsty_lang.casing_tools import LOWER_OP, MODULE, UPPER_OP

REPLY_OPS = f"op === {json.dumps(LOWER_OP)} || op === {json.dumps(UPPER_OP)} || "
REPLY_TYPES = """\
      if (op === 'casing-lower' || op === 'casing-upper') {
        if (typeof value !== 'string') throw new Error('Invalid Unicode casing reply');
        return value;
      }
"""
RUNTIME = """\
function __unicodeCase(value, locale, op) {
  __textSize(value);
  if (typeof locale !== 'string') throw new TypeError('Expected a String locale profile');
  if (locale.length > 3) throw new RangeError('Expected a casing locale profile (und, tr, az, lt)');
  const result = __broker(op, {value, locale, casing_version: __UCD_VERSION__});
  __textSize(result);
  return result;
}
__stdlib.set(__CASING_MODULE__, () => new Map([
  ['lower', __stdlibFunction((value, locale) => __unicodeCase(value, locale, 'casing-lower'), 2)],
  ['upper', __stdlibFunction((value, locale) => __unicodeCase(value, locale, 'casing-upper'), 2)],
]));
""".replace("__CASING_MODULE__", json.dumps(MODULE)).replace(
    "__UCD_VERSION__", json.dumps(UNICODE_VERSION)
)
