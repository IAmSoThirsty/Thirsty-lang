"""Typed private-broker transport for the optional Node crypto namespace."""

import json

from utf.thirsty_lang.crypto_tools import (
    COMPUTATIONS,
    MAX_CRYPTO_BYTES,
    MAX_KEY_TEXT,
    MAX_SIGNATURE_TEXT,
    MODULE,
    random_bytes,
    uuid4,
)
from utf.thirsty_lang.js_input import decode_file_hex

COMPUTE = "crypto-compute"
RANDOM_BYTES = "crypto-random-bytes"
UUID4 = "crypto-uuid4"
ENTROPY_OPS = (RANDOM_BYTES, UUID4)

# Data and HMAC keys take text or octets. The other key slots take fixed keys.
_SIGN = ("data", "seed")
_VERIFY = ("data", "signature", "public")
_MAC = ("data", "data")
_ARGUMENTS = {
    "sha256": ("data",),
    "hmac": _MAC,
    "hmac_sha256": _MAC,
    "verify_hmac": (*_MAC, "mac"),
    "sign": _SIGN,
    "ed25519_sign": _SIGN,
    "public_key": ("seed",),
    "verify": _VERIFY,
    "ed25519_verify": _VERIFY,
}


def _decode_argument(kind: str, value: object) -> object:
    if value is None and kind in {"mac", "signature", "public"}:
        return None
    if type(value) is str:
        limit = {
            "seed": MAX_KEY_TEXT,
            "public": MAX_KEY_TEXT,
            "signature": MAX_SIGNATURE_TEXT,
            "mac": 64,
        }.get(kind, MAX_CRYPTO_BYTES)
        if len(value) <= limit:
            return value
    elif kind in {"data", "seed", "public"}:
        if type(value) is list and len(value) == 2 and value[0] == "bytes":
            hex_data = value[1]
            limit = MAX_CRYPTO_BYTES if kind == "data" else 32
            if type(hex_data) is str and len(hex_data) <= 2 * limit:
                return decode_file_hex(hex_data)
    raise ValueError("Invalid crypto argument")


def crypto_response(op: str, value: object) -> bytes:
    answer: str | bool
    if op == RANDOM_BYTES:
        answer = random_bytes(value)
    elif op == UUID4:
        answer = uuid4()
    elif op == COMPUTE:
        if type(value) is not dict or set(value) != {"name", "args"}:
            raise ValueError("Invalid crypto request")
        name, args = value["name"], value["args"]
        if type(name) is not str or name not in _ARGUMENTS or type(args) is not list:
            raise ValueError("Invalid crypto operation")
        kinds = _ARGUMENTS[name]
        if len(args) != len(kinds):
            raise ValueError("Invalid crypto argument count")
        answer = COMPUTATIONS[name](
            *(
                _decode_argument(kind, raw)
                for kind, raw in zip(kinds, args, strict=True)
            )
        )
    else:
        raise ValueError("Invalid crypto broker operation")
    return json.dumps(answer, ensure_ascii=True).encode("ascii")


CRYPTO_RUNTIME = (
    f"\nconst __cryptoLimit = {MAX_CRYPTO_BYTES}, __cryptoKeyText = {MAX_KEY_TEXT};\n"
    f"const __cryptoSignatureText = {MAX_SIGNATURE_TEXT};\n"
    f"const __cryptoSpecs = {json.dumps(list(_ARGUMENTS.items()))};\n"
    f"const [__cryptoModule, __cryptoCompute, __cryptoRandom, __cryptoUuid] = "
    f"{json.dumps([MODULE, COMPUTE, RANDOM_BYTES, UUID4])};\n" + r"""
function __cryptoArgument(kind, value) {
  if (kind === 'signature' || kind === 'mac') {
    const limit = kind === 'signature' ? __cryptoSignatureText : 64;
    return typeof value === 'string' && value.length <= limit ? value : null;
  }
  if (typeof value === 'string') {
    if (kind === 'data') {
      if (__textSize(value) > __cryptoLimit) throw new RangeError('Crypto input exceeds its byte limit');
    } else if (value.length > __cryptoKeyText) {
      if (kind === 'public') return null;
      throw new RangeError('Expected a 32-byte Ed25519 key');
    }
    return value;
  }
  const sequence = __immutableSequences.get(value);
  const limit = kind === 'data' ? __cryptoLimit : 32;
  if (kind === 'public' && (sequence?.kind !== 'bytes' || sequence.items.length !== 32)) return null;
  if (sequence?.kind !== 'bytes') throw new TypeError('Expected text or immutable bytes');
  if (sequence.items.length > limit) throw new RangeError('Crypto input exceeds its byte limit');
  const buffer = Buffer.alloc(sequence.items.length);
  for (let index = 0; index < buffer.length; index++) {
    if ((index & 255) === 0) __step('crypto input bytes');
    buffer[index] = Number(sequence.items[index]);
  }
  return ['bytes', buffer.toString('hex')];
}
__stdlib.set(__cryptoModule, () => {
  const result = new Map(__cryptoSpecs.map(([name, kinds]) => [name, __stdlibFunction((...args) => {
    const values = kinds.map((kind, index) => __cryptoArgument(kind, args[index]));
    const answer = __broker(__cryptoCompute, {value: {name, args: values}});
    const expected = name.includes('verify') ? 'boolean' : 'string';
    if (typeof answer !== expected) __failTerminal('Invalid crypto operation reply');
    return answer;
  }, kinds.length)]));
  result.set('random_bytes', __stdlibFunction(count => {
    if (typeof count !== 'bigint' || count < 0n || count > BigInt(__cryptoLimit)) {
      throw new RangeError('random_bytes length must be an integer from 0 to 1048576');
    }
    return __readInput(__cryptoRandom, {value: Number(count)});
  }, 1));
  result.set('uuid4', __stdlibFunction(() => __readInput(__cryptoUuid, {}), 0));
  return result;
});
"""
)
