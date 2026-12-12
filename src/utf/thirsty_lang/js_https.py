"""Node host binding for authorized pinned HTTPS requests."""

from utf.thirsty_lang.https_tools import (
    DEFAULT_MEDIA_TYPE,
    DEFAULT_TIMEOUT_MS,
    GET_OP,
    MAX_BODY_BYTES,
    MAX_TIMEOUT_MS,
    MAX_UPLOAD_BYTES,
    MODULE,
    POST_OP,
)

REPLY_OPS = f"op === '{GET_OP}' || op === '{POST_OP}' || "
def response_types(condition: str) -> str:
    return f"""      if ({condition}) {{
        if (!Array.isArray(value) || value.length !== 2 || !Number.isInteger(value[0]) ||
            value[0] < 200 || value[0] > 599 || typeof value[1] !== 'string' ||
            value[1].length % 2 !== 0 || value[1].length > 2 * {MAX_BODY_BYTES} ||
            /[^0-9a-f]/.test(value[1])) throw new Error('Invalid HTTPS reply');
        return new __GuestDictionary([
          ['status', BigInt(value[0])],
          ['body', __immutable('bytes', Array.from(Buffer.from(value[1], 'hex'), BigInt))],
        ]);
      }}
"""
REPLY_TYPES = response_types(f"op === '{GET_OP}' || op === '{POST_OP}'")


def https_runtime(
    module: str,
    get: str,
    post: str,
    get_op: str,
    post_op: str,
    send: str = "__broker",
    additional_exports: str = "",
) -> str:
    return f"""__stdlib.set('{module}', () => new Map([
  ['{get}', __stdlibFunction((url, peer, timeout = {DEFAULT_TIMEOUT_MS}n, limit = {MAX_BODY_BYTES}n) => {{
    if (__pure) throw new Error('HTTPS requests are not allowed in a pure module');
    if (typeof url !== 'string' || typeof peer !== 'string' ||
        typeof timeout !== 'bigint' || timeout < 1n || timeout > {MAX_TIMEOUT_MS}n ||
        typeof limit !== 'bigint' || limit < 0n || limit > {MAX_BODY_BYTES}n) {{
      throw new TypeError('Expected an HTTPS URL, numeric peer and bounded Int limits');
    }}
    return {send}('{get_op}', {{value: url, peer, timeout: Number(timeout), limit: Number(limit)}});
  }}, 2, 4)],
  ['{post}', __stdlibFunction((url, peer, body, media = '{DEFAULT_MEDIA_TYPE}', timeout = {DEFAULT_TIMEOUT_MS}n, limit = {MAX_BODY_BYTES}n) => {{
    if (__pure) throw new Error('HTTPS requests are not allowed in a pure module');
    const record = __immutableSequences.get(body);
    if (record?.kind !== 'bytes' || record.items.length > {MAX_UPLOAD_BYTES}) {{
      throw new TypeError('Expected HTTPS POST Bytes of at most {MAX_UPLOAD_BYTES} bytes');
    }}
    if (typeof url !== 'string' || typeof peer !== 'string' || typeof media !== 'string' ||
        media.length > 127 ||
        typeof timeout !== 'bigint' || timeout < 1n || timeout > {MAX_TIMEOUT_MS}n ||
        typeof limit !== 'bigint' || limit < 0n || limit > {MAX_BODY_BYTES}n) {{
      throw new TypeError('Expected an HTTPS URL, numeric peer, media type and bounded Int limits');
    }}
    const buffer = Buffer.alloc(record.items.length);
    for (let index = 0; index < buffer.length; index++) {{
      if ((index & 255) === 0) __step('HTTPS POST body');
      buffer[index] = Number(record.items[index]);
    }}
    return {send}('{post_op}', {{
      value: url, peer, hex: buffer.toString('hex'), media_type: media,
      timeout: Number(timeout), limit: Number(limit),
    }});
  }}, 3, 6)],
{additional_exports}]));
"""


RUNTIME = https_runtime(MODULE, "get", "post", GET_OP, POST_OP)
