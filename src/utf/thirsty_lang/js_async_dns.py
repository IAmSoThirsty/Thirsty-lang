"""Generated host bindings for asynchronous DNS Task values."""

from utf.thirsty_lang.async_dns import (
    BEGIN_OP,
    CANCEL_OP,
    JOIN_OP,
    MODULE,
    OPS,
    TASK_TAG,
)
from utf.thirsty_lang.dns_tools import DEFAULT_TIMEOUT_MS, MAX_ADDRESSES, MAX_TIMEOUT_MS
from utf.thirsty_lang.js_tasks import ticket_types

REPLY_OPS = "".join(f"op === '{op}' || " for op in OPS)
REPLY_TYPES = ticket_types(f"op === '{BEGIN_OP}'", CANCEL_OP) + f"""
      if (op === '{JOIN_OP}') {{
        const addresses = __decodeJson(value);
        if (!Array.isArray(addresses) || addresses.length === 0 || addresses.length > {MAX_ADDRESSES} ||
            addresses.some(item => typeof item !== 'string')) {{
          throw new Error('Invalid DNS task result');
        }}
        return __immutable('tuple', addresses);
      }}
"""

RUNTIME = f"""
__stdlib.set('{MODULE}', () => new Map([
  ['begin', __stdlibFunction((host, timeout = {DEFAULT_TIMEOUT_MS}n) => {{
    if (__pure) throw new Error('DNS lookup is not allowed in a pure module');
    if (typeof host !== 'string' || host.length > 254) throw new TypeError('Expected an ASCII DNS name');
    if (typeof timeout !== 'bigint' || timeout < 1n || timeout > {MAX_TIMEOUT_MS}n) {{
      throw new RangeError('DNS timeout must be an Int from 1 to {MAX_TIMEOUT_MS} milliseconds');
    }}
    return __makeTask(__broker('{BEGIN_OP}', {{value: host, timeout: Number(timeout)}}), '{TASK_TAG}', '{JOIN_OP}', '{CANCEL_OP}');
  }}, 1, 2)],
  ['join', __stdlibFunction(value => __call(__requireTask(value, '{TASK_TAG}').join, [], 'DNS task join'), 1)],
  ['cancel', __stdlibFunction(value => __broker('{CANCEL_OP}', {{value: __requireTask(value, '{TASK_TAG}').ticket}}), 1)],
]));
"""
