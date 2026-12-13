"""Exact binary integer conversion for governed Node builds."""

import json

from utf.thirsty_lang.binary_codec import BYTES_PER_STEP, MAX_WIDTH, MODULE

BINARY_RUNTIME = (
    f"\nconst __binaryMaxWidth = {MAX_WIDTH}n;\n"
    f"const __binaryBytesPerStep = {BYTES_PER_STEP};\n" + r"""
function __binaryFormat(order, signed) {
  if (typeof order !== 'string' || typeof signed !== 'boolean') {
    throw new TypeError('Binary conversion requires a String byte order and Bool signedness');
  }
  if (order !== 'big' && order !== 'little') {
    throw new RangeError("Binary byte order must be 'big' or 'little'");
  }
}

function __binaryCharge(width) {
  if (width < 1n || width > __binaryMaxWidth) {
    throw new RangeError('Binary width must be between 1 and ' + __binaryMaxWidth + ' bytes');
  }
  const length = Number(width);
  for (let index = 0; index < length; index += __binaryBytesPerStep) __step('binary integer');
  return length;
}

function __binaryEncode(value, width, order, signed) {
  if (typeof value !== 'bigint' || typeof width !== 'bigint') {
    throw new TypeError('Binary encoding requires an Int value and width');
  }
  __binaryFormat(order, signed);
  const length = __binaryCharge(width);
  const modulus = 1n << (8n * width);
  const upper = signed ? modulus >> 1n : modulus;
  if (value < (signed ? -upper : 0n) || value >= upper) {
    throw new RangeError('Integer does not fit the requested binary field');
  }
  __reserveSequenceUnits(length);
  const unsigned = value < 0n ? modulus + value : value;
  const octets = Buffer.from(unsigned.toString(16).padStart(2 * length, '0'), 'hex');
  if (order === 'little') octets.reverse();
  return __immutable('bytes', Array.from(octets, value => BigInt(value)));
}

function __binaryDecode(value, order, signed) {
  const bytes = __immutableSequences.get(value);
  if (bytes?.kind !== 'bytes') throw new TypeError('Binary decoding requires Bytes');
  __binaryFormat(order, signed);
  const length = __binaryCharge(BigInt(bytes.items.length));
  const octets = Buffer.from(bytes.items.map(value => Number(value)));
  if (order === 'little') octets.reverse();
  const unsigned = BigInt('0x' + octets.toString('hex'));
  return signed && octets[0] >= 128 ? unsigned - (1n << (8n * BigInt(length))) : unsigned;
}
""" + f"\n__stdlib.set({json.dumps(MODULE)}, () => new Map([\n"
    "  ['encode_int', __stdlibFunction(__binaryEncode, 4)],\n"
    "  ['decode_int', __stdlibFunction(__binaryDecode, 3)],\n"
    "]));\n"
)
