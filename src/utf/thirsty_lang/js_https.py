"""Node host binding for an authorized pinned HTTPS GET."""

from utf.thirsty_lang.https_tools import (
    DEFAULT_TIMEOUT_MS,
    GET_OP,
    MAX_BODY_BYTES,
    MAX_TIMEOUT_MS,
    MODULE,
)

REPLY_OPS = f"op === '{GET_OP}' || "
REPLY_TYPES = f"""      if (op === '{GET_OP}') {{
        if (!Array.isArray(value) || value.length !== 2 || !Number.isInteger(value[0]) ||
            value[0] < 200 || value[0] > 599 || typeof value[1] !== 'string' ||
            value[1].length % 2 !== 0 || value[1].length > 2 * {MAX_BODY_BYTES} ||
            /[^0-9a-f]/.test(value[1])) throw new Error('Invalid HTTPS reply');
        return new Map([
          ['status', BigInt(value[0])],
          ['body', __immutable('bytes', Array.from(Buffer.from(value[1], 'hex'), BigInt))],
        ]);
      }}
"""
RUNTIME = f"""__stdlib.set('{MODULE}', () => new Map([
  ['get', __stdlibFunction((url, peer, timeout = {DEFAULT_TIMEOUT_MS}n, limit = {MAX_BODY_BYTES}n) => {{
    if (__pure) throw new Error('HTTPS requests are not allowed in a pure module');
    if (typeof url !== 'string' || typeof peer !== 'string' ||
        typeof timeout !== 'bigint' || timeout < 1n || timeout > {MAX_TIMEOUT_MS}n ||
        typeof limit !== 'bigint' || limit < 0n || limit > {MAX_BODY_BYTES}n) {{
      throw new TypeError('Expected an HTTPS URL, numeric peer and bounded Int limits');
    }}
    return __broker('{GET_OP}', {{value: url, peer, timeout: Number(timeout), limit: Number(limit)}});
  }}, 2, 4)],
]));
"""
