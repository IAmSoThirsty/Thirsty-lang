"""Governed Node bindings for lazy HTTPS response bodies."""

from utf.thirsty_lang.https_stream import (
    BYTES_PER_STEP,
    CLOSE_OP,
    DEFAULT_CHUNK_BYTES,
    MODULE,
    OPEN_OP,
    OPS,
    PULL_OP,
)
from utf.thirsty_lang.https_tools import (
    DEFAULT_TIMEOUT_MS,
    MAX_BODY_BYTES,
    MAX_STREAM_CHUNK_BYTES,
    MAX_TIMEOUT_MS,
)

REPLY_OPS = "".join(f"op === '{operation}' || " for operation in OPS)
REPLY_TYPES = f"""      if (op === '{OPEN_OP}') {{
        if (typeof value !== 'string' || !/^[0-9a-f]{{32}}$/.test(value)) {{
          throw new Error('Invalid HTTPS stream ticket');
        }}
        return value;
      }}
      if (op === '{PULL_OP}') {{
        if (value === null) return null;
        if (typeof value !== 'string' || !value.length || value.length % 2 !== 0 ||
            value.length > 2 * {MAX_STREAM_CHUNK_BYTES} || /[^0-9a-f]/.test(value)) {{
          throw new Error('Invalid HTTPS stream chunk reply');
        }}
        return value;
      }}
      if (op === '{CLOSE_OP}') {{
        if (value !== true) throw new Error('Invalid HTTPS stream close reply');
        return value;
      }}
"""

RUNTIME = f"""
__stdlib.set('{MODULE}', () => new Map([
  ['get', __stdlibFunction((url, peer, timeout = {DEFAULT_TIMEOUT_MS}n,
                            limit = {MAX_BODY_BYTES}n, chunk = {DEFAULT_CHUNK_BYTES}n) => {{
    if (typeof url !== 'string' || typeof peer !== 'string' ||
        typeof timeout !== 'bigint' || timeout < 1n || timeout > {MAX_TIMEOUT_MS}n ||
        typeof limit !== 'bigint' || limit < 0n || limit > {MAX_BODY_BYTES}n ||
        typeof chunk !== 'bigint' || chunk < 1n || chunk > {MAX_STREAM_CHUNK_BYTES}n) {{
      throw new TypeError('Expected an HTTPS URL, numeric peer and bounded Int stream limits');
    }}
    return __makeGenerator(function* () {{
      if (__pure) throw new Error('HTTPS streams are not allowed in a pure module');
      const ticket = __broker('{OPEN_OP}', {{
        value: url, peer, timeout: Number(timeout), limit: Number(limit), chunk: Number(chunk),
      }});
      let remaining = Number(limit);
      try {{
        while (true) {{
          const hex = __broker('{PULL_OP}', {{value: ticket}});
          if (hex === null) return;
          const size = hex.length / 2;
          if (size > Number(chunk) || size > remaining) {{
            __failTerminal('HTTPS stream reply exceeds its limits');
          }}
          remaining -= size;
          for (let offset = 0; offset < size; offset += {BYTES_PER_STEP}) __step('HTTPS stream chunk');
          yield __immutable('bytes', Array.from(Buffer.from(hex, 'hex'), BigInt));
        }}
      }} finally {{
        if (!__terminalError) __broker('{CLOSE_OP}', {{value: ticket}});
      }}
    }});
  }}, 2, 5)],
]));
"""
