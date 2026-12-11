"""Node host binding for the governed system resolver."""

from utf.thirsty_lang.dns_tools import (
    DEFAULT_TIMEOUT_MS,
    LOOKUP_OP,
    MAX_TIMEOUT_MS,
    MODULE,
)

REPLY_OPS = f"op === '{LOOKUP_OP}' || "
REPLY_TYPES = f"      if (op === '{LOOKUP_OP}') return __decodeJson(value);\n"
RUNTIME = f"""__stdlib.set('{MODULE}', () => new Map([
  ['lookup', __stdlibFunction((host, timeout = {DEFAULT_TIMEOUT_MS}n) => {{
    if (__pure) throw new Error('DNS lookup is not allowed in a pure module');
    if (typeof host !== 'string' || host.length > 254) throw new TypeError('Expected an ASCII DNS name');
    if (typeof timeout !== 'bigint' || timeout < 1n || timeout > {MAX_TIMEOUT_MS}n) {{
      throw new RangeError('DNS timeout must be an Int from 1 to {MAX_TIMEOUT_MS} milliseconds');
    }}
    return __broker('{LOOKUP_OP}', {{value: host, timeout: Number(timeout)}});
  }}, 1, 2)],
]));
"""
