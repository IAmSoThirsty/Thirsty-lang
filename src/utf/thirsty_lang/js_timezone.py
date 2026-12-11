"""Optional governed Node bindings to the pinned IANA snapshot."""

import json

from utf.thirsty_lang._timezone_data import TZDB_SHA256, TZDB_VERSION
from utf.thirsty_lang.time_tools import MAX_INSTANT, MIN_INSTANT
from utf.thirsty_lang.timezone_tools import FORMAT_OP, MODULE, OFFSET_OP, RESOLVE_OP

REPLY_OPS = "".join(
    f"op === {json.dumps(op)} || " for op in (FORMAT_OP, OFFSET_OP, RESOLVE_OP)
)
REPLY_TYPES = r"""
      if (op === 'timezone-resolve' || op === 'timezone-offset') {
        if (typeof value !== 'string' || value.length > 19 ||
            !/^(?:0|-?[1-9][0-9]*)$/.test(value)) {
          throw new Error('Invalid time zone integer reply');
        }
        const number = BigInt(value);
        if (op === 'timezone-resolve' && (number < __tzMinInstant || number > __tzMaxInstant) ||
            op === 'timezone-offset' && (number <= -86400n || number >= 86400n)) {
          throw new Error('Out-of-range time zone reply');
        }
        return number;
      }
      if (op === 'timezone-format') {
        if (typeof value !== 'string' || value.length > 35 ||
            !/^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}[+-][0-9]{2}:[0-9]{2}(?::[0-9]{2})?$/.test(value)) {
          throw new Error('Invalid time zone timestamp reply');
        }
        return value;
      }
"""

RUNTIME = (
    f"const __tzMinInstant = {MIN_INSTANT}n, __tzMaxInstant = {MAX_INSTANT}n;\n"
    + """\
function __timeZoneName(zone) {
  if (typeof zone !== 'string' || zone.length > 128 ||
      !/^[A-Za-z0-9_+-]+(?:\\/[A-Za-z0-9_+-]+)*$/.test(zone)) {
    throw new TypeError('Expected an IANA time zone name');
  }
  return zone;
}
function __zoneInstant(op, value, zone) {
  if (typeof value !== 'bigint') throw new TypeError('Expected an Int time argument');
  if (value < __tzMinInstant || value > __tzMaxInstant) {
    throw new RangeError('UTC instant is outside years 0001 through 9999');
  }
  return __broker(op, {value: value.toString(), zone: __timeZoneName(zone), tzdb_version: __TZDB_VERSION__, tzdb_sha256: __TZDB_SHA256__});
}
__stdlib.set(__TZDB_MODULE__, () => new Map([
  ['format_local', __stdlibFunction((value, zone) => __zoneInstant('timezone-format', value, zone), 2)],
  ['offset_seconds', __stdlibFunction((value, zone) => __zoneInstant('timezone-offset', value, zone), 2)],
  ['resolve_local', __stdlibFunction((value, zone, occurrence) => {
    if (typeof value !== 'string' || value.length > 26) {
      throw new TypeError('Expected a local timestamp without an offset');
    }
    if (!['reject', 'earlier', 'later'].includes(occurrence)) {
      throw new TypeError('Expected a local time occurrence (reject, earlier, later)');
    }
    return __broker('timezone-resolve', {value, zone: __timeZoneName(zone), occurrence, tzdb_version: __TZDB_VERSION__, tzdb_sha256: __TZDB_SHA256__});
  }, 3)],
]));
""".replace("__TZDB_MODULE__", json.dumps(MODULE))
    .replace("__TZDB_VERSION__", json.dumps(TZDB_VERSION))
    .replace("__TZDB_SHA256__", json.dumps(TZDB_SHA256))
)
