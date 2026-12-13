"""TSCG-B text frames in governed Node artifacts."""

import json
import zlib

from utf.tscg_b.core import (
    CRC32_SIZE,
    FLAG_NONE,
    HEADER_SIZE,
    MAGIC,
    MAX_PAYLOAD_SIZE,
    MIN_FRAME_SIZE,
    VERSION,
)

TSCGB_MODULE = "thirst::tscgb"

# zlib complements its initial and final states. An all-ones seed and
# reversing the result expose the reflected CRC-32 table entries directly.
_CRC32_TABLE = [
    zlib.crc32(bytes([octet]), 0xFFFFFFFF) ^ 0xFFFFFFFF for octet in range(256)
]

TSCGB_RUNTIME = (
    f"\nconst __tscgbMagic = Buffer.from({json.dumps(MAGIC.decode('ascii'))}, 'ascii');\n"
    f"const __tscgbVersion = {VERSION};\n"
    f"const __tscgbFlags = {FLAG_NONE};\n"
    f"const __tscgbHeaderSize = {HEADER_SIZE};\n"
    f"const __tscgbMinimumSize = {MIN_FRAME_SIZE};\n"
    f"const __tscgbMaxPayload = {MAX_PAYLOAD_SIZE};\n"
    f"const __tscgbCrcSize = {CRC32_SIZE};\n"
    f"const __tscgbCrcTable = {json.dumps(_CRC32_TABLE, separators=(',', ':'))};\n"
    + r"""
const {createHash: __tscgbHasher} = require('node:crypto');

function __tscgbCRC32(bytes) {
  let crc = 0xffffffff;
  for (let index = 0; index < bytes.length; index++) {
    if ((index & 255) === 0) __step('TSCG-B CRC32');
    crc = (crc >>> 8) ^ __tscgbCrcTable[(crc ^ bytes[index]) & 255];
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function __tscgbDigest(bytes) {
  return __tscgbHasher('sha256').update(bytes).digest();
}

function __encodeTscgb(text) {
  if (typeof text !== 'string') throw new TypeError('TSCG-B text must be a string');
  // Validate without debiting steps or silently replacing lone surrogates.
  if (text.length > __tscgbMaxPayload || Buffer.byteLength(text, 'utf8') > __tscgbMaxPayload) {
    throw new RangeError('TSCG-B payload exceeds 65535 bytes');
  }
  if (/[\ud800-\udfff]/u.test(text)) throw new TypeError('TSCG-B text contains an invalid Unicode scalar');
  const size = __textSize(text);
  __reserveSequenceUnits(__tscgbMinimumSize + size);
  const payload = Buffer.from(text, 'utf8');
  const payloadEnd = __tscgbHeaderSize + payload.length;
  const digestStart = payloadEnd + __tscgbCrcSize;
  const frame = Buffer.alloc(__tscgbMinimumSize + payload.length);
  __tscgbMagic.copy(frame);
  frame[4] = __tscgbVersion;
  frame[5] = __tscgbFlags;
  frame.writeUInt16BE(payload.length, 6);
  payload.copy(frame, __tscgbHeaderSize);
  frame.writeUInt32BE(__tscgbCRC32(frame.subarray(0, payloadEnd)), payloadEnd);
  __tscgbDigest(frame.subarray(0, digestStart)).copy(frame, digestStart);
  return __immutable('bytes', Array.from(frame, byte => BigInt(byte)));
}

function __decodeTscgb(value) {
  const immutable = __immutableSequences.get(value);
  const octets = immutable?.kind === 'bytes' ? immutable.items : value;
  if (!Array.isArray(octets)) {
    throw new TypeError('TSCG-B frame must be bytes or a list of octets');
  }
  if (octets.length > __tscgbMinimumSize + __tscgbMaxPayload) {
    throw new RangeError('TSCG-B text frame exceeds the maximum length');
  }
  const frame = Buffer.alloc(octets.length);
  for (let index = 0; index < frame.length; index++) {
    if ((index & 255) === 0) __step('TSCG-B octets');
    const octet = octets[index];
    if (typeof octet !== 'bigint' || octet < 0n || octet > 255n) {
      throw new RangeError('TSCG-B octets must be integers from 0 to 255');
    }
    frame[index] = Number(octet);
  }
  if (frame.length < __tscgbMinimumSize) throw new RangeError('Frame too short');
  if (!frame.subarray(0, __tscgbMagic.length).equals(__tscgbMagic)) {
    throw new Error('Invalid magic');
  }
  if (frame[4] !== __tscgbVersion) throw new Error('Unsupported version');
  const payloadLength = frame.readUInt16BE(6);
  const frameLength = __tscgbMinimumSize + payloadLength;
  if (frame.length < frameLength) throw new RangeError('Frame too short for payload');
  if (frame.length !== frameLength) throw new Error('Expected exactly one TSCG-B frame');

  const payloadEnd = __tscgbHeaderSize + payloadLength;
  const digestStart = payloadEnd + __tscgbCrcSize;
  if (frame.readUInt32BE(payloadEnd) !== __tscgbCRC32(frame.subarray(0, payloadEnd))) {
    throw new Error('CRC32 mismatch');
  }
  if (!frame.subarray(digestStart).equals(__tscgbDigest(frame.subarray(0, digestStart)))) {
    throw new Error('SHA-256 mismatch');
  }
  let text;
  try {
    // Keep a leading U+FEFF, just as Python's strict UTF-8 codec does.
    text = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true})
      .decode(frame.subarray(__tscgbHeaderSize, payloadEnd));
  } catch {
    throw new Error('Invalid UTF-8 in TSCG-B payload');
  }
  if (frame[5] !== __tscgbFlags) throw new Error('TSCG-B text frames require zero flags');
  __reserveSequenceUnits(text.length);
  return text;
}
"""
    + f"""
__stdlib.set({json.dumps(TSCGB_MODULE)}, () => new Map([
  ['encode', __stdlibFunction(__encodeTscgb, 1)],
  ['decode', __stdlibFunction(__decodeTscgb, 1)],
]));
"""
)
