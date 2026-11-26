"""Emit the governed Node conversion for repeat counts."""

import json
import sys
import unicodedata
from functools import cache

from utf.thirsty_lang.text_tools import WHITE_SPACE


@cache
def _decimal_zeroes() -> tuple[int, ...]:
    # Source the table from the reference's Unicode database. Each decimal
    # set starts at its own zero and has ten consecutive scalar values.
    return tuple(
        scalar
        for scalar in range(128, sys.maxunicode + 1)
        if unicodedata.decimal(chr(scalar), -1) == 0
    )


def times_runtime() -> str:
    """Use the current reference digit inventory and integer-text limit."""
    return (
        """function __timesCount(value, loc) {
  if (typeof value === 'bigint') return value;
  if (typeof value === 'boolean') return value ? 1n : 0n;
  if (typeof value === 'number' && Number.isFinite(value)) return BigInt(Math.trunc(value));

  const record = __immutableSequences.get(value);
  const bytes = record?.kind === 'bytes' ? record.items : null;
  if (typeof value !== 'string' && bytes === null) {
    throw new TypeError(loc + ': invalid times count');
  }

"""
        + f"  const digitLimit = {sys.get_int_max_str_digits()};\n"
        + f"  const decimalZeroes = {json.dumps(_decimal_zeroes())};\n"
        + f"  const whiteSpace = {json.dumps(WHITE_SPACE)};\n"
        + r"""  let text = '', digitCount = 0;
  for (const unit of bytes ?? value) {
    __step(loc);
    const code = bytes === null ? unit.codePointAt(0) : Number(unit);
    if (bytes !== null && code > 127) throw new TypeError(loc + ': invalid times count');
    const character = String.fromCodePoint(code);
    if (whiteSpace.includes(character)) {
      text += ' ';
    } else if (character === '+' || character === '-' || character === '_') {
      text += character;
    } else {
      const zero = code < 128 ? 48 : decimalZeroes.find(start => code >= start && code - start < 10);
      const digit = code - zero;
      if (!Number.isInteger(digit) || digit < 0 || digit > 9) {
        throw new TypeError(loc + ': invalid times count');
      }
      if (++digitCount > digitLimit && digitLimit !== 0) {
        throw new RangeError(loc + ': times count exceeds the integer text digit limit');
      }
      text += String(digit);
    }
  }

  text = text.trim();
  if (!/^[+-]?[0-9](?:_?[0-9])*$/.test(text)) {
    throw new TypeError(loc + ': invalid times count');
  }
  return BigInt(text.replaceAll('_', ''));
}
"""
    )
