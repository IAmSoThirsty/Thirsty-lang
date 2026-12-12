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

REPLY_OPS = "".join(f"op === '{op}' || " for op in OPS)
REPLY_TYPES = f"""
      if (op === '{BEGIN_OP}') {{
        if (typeof value !== 'string' || !/^[0-9a-f]{{32}}$/.test(value)) throw new Error('Invalid DNS task ticket');
        return value;
      }}
      if (op === '{JOIN_OP}') {{
        const addresses = __decodeJson(value);
        if (!Array.isArray(addresses) || addresses.length === 0 || addresses.length > {MAX_ADDRESSES} ||
            addresses.some(item => typeof item !== 'string')) {{
          throw new Error('Invalid DNS task result');
        }}
        return __immutable('tuple', addresses);
      }}
      if (op === '{CANCEL_OP}') {{
        if (value !== true) throw new Error('Invalid DNS task cancellation reply');
        return value;
      }}
"""

RUNTIME = f"""
const __dnsTasks = new WeakMap();
function __requireDnsTask(value) {{
  const task = __dnsTasks.get(value);
  if (!task) throw new TypeError('Expected an asynchronous DNS Task');
  return task;
}}
__stdlib.set('{MODULE}', () => new Map([
  ['begin', __stdlibFunction((host, timeout = {DEFAULT_TIMEOUT_MS}n) => {{
    if (__pure) throw new Error('DNS lookup is not allowed in a pure module');
    if (typeof host !== 'string' || host.length > 254) throw new TypeError('Expected an ASCII DNS name');
    if (typeof timeout !== 'bigint' || timeout < 1n || timeout > {MAX_TIMEOUT_MS}n) {{
      throw new RangeError('DNS timeout must be an Int from 1 to {MAX_TIMEOUT_MS} milliseconds');
    }}
    const ticket = __broker('{BEGIN_OP}', {{value: host, timeout: Number(timeout)}});
    const task = Object.freeze(Object.create(null));
    const join = __captureMode(() => {{
      if (__pure) throw new Error('DNS lookup is not allowed in a pure module');
      return __broker('{JOIN_OP}', {{value: ticket}});
    }});
    __dnsTasks.set(task, {{ticket, join}});
    __nominalValues.set(task, {{name: 'Task', tag: '{TASK_TAG}'}});
    return task;
  }}, 1, 2)],
  ['join', __stdlibFunction(value => __call(__requireDnsTask(value).join, [], 'DNS task join'), 1)],
  ['cancel', __stdlibFunction(value => __broker('{CANCEL_OP}', {{value: __requireDnsTask(value).ticket}}), 1)],
]));
"""
