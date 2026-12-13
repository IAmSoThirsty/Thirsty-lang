"""Optional verified Node runtime for Unicode casing."""

import json

from utf.thirsty_lang._casing_data import UNICODE_VERSION
from utf.thirsty_lang.casing_tools import LOCALES, LOWER_OP, MODULE, UPPER_OP

REPLY_OPS = f"op === {json.dumps(LOWER_OP)} || op === {json.dumps(UPPER_OP)} || "
REPLY_TYPES = """\
      if (op === 'casing-lower' || op === 'casing-upper') {
        if (typeof value !== 'string') throw new Error('Invalid Unicode casing reply');
        return value;
      }
"""
RUNTIME = (
    """\
function __unicodeCase(value, locale, op) {
  if (typeof value !== 'string') throw new TypeError('Expected a String');
  if (typeof locale !== 'string') throw new TypeError('Expected a String locale profile');
  if (locale.length > 3 || /[^a-zA-Z]/.test(locale) || !__LOCALES__.includes(locale.toLowerCase())) {
    throw new RangeError('Expected a casing locale profile (und, tr, az, lt)');
  }
  __textSize(value);
  if (op === 'casing-lower') {
    // The context-sensitive lowercase mapping also reads the input backwards.
    let scanned = 0;
    for (const _ of value) if ((scanned++ & 255) === 0) __step('casing context');
  }
  const result = __broker(op, {value, locale, casing_version: __UCD_VERSION__, result_units: __unicodeResultLimit()});
  __textSize(result);
  __reserveSequenceUnits(result.length);
  return result;
}
__stdlib.set(__CASING_MODULE__, () => new Map([
  ['lower', __stdlibFunction((value, locale) => __unicodeCase(value, locale, 'casing-lower'), 2)],
  ['upper', __stdlibFunction((value, locale) => __unicodeCase(value, locale, 'casing-upper'), 2)],
]));
""".replace("__CASING_MODULE__", json.dumps(MODULE))
    .replace("__UCD_VERSION__", json.dumps(UNICODE_VERSION))
    .replace("__LOCALES__", json.dumps(LOCALES))
)
