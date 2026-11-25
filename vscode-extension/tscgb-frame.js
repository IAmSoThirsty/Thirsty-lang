"use strict";

const { createHash } = require("crypto");
const { TextDecoder } = require("util");

// Wire layout from utf.tscg_b.core: header, UTF-8 payload, CRC32, SHA-256.
const MAGIC = Buffer.from("TSGB");
const HEADER_SIZE = 8;
const CRC32_SIZE = 4;
const SHA256_SIZE = 32;
const FRAME_OVERHEAD = HEADER_SIZE + CRC32_SIZE + SHA256_SIZE;
const MAX_FRAME_SIZE = FRAME_OVERHEAD + 0xffff;

function crc32(bytes) {
    let crc = 0xffffffff;
    for (const byte of bytes) {
        crc ^= byte;
        for (let bit = 0; bit < 8; bit++) {
            crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
        }
    }
    return (crc ^ 0xffffffff) >>> 0;
}

function decodeFrame(frame) {
    if (frame.length < FRAME_OVERHEAD || frame.length > MAX_FRAME_SIZE) {
        throw new Error("Invalid TSCG-B frame size.");
    }
    if (!frame.subarray(0, MAGIC.length).equals(MAGIC)) {
        throw new Error("Invalid TSCG-B magic bytes.");
    }
    if (frame[4] !== 1 || frame[5] !== 0) {
        throw new Error("The viewer supports TSCG-B version 1 text frames with zero flags.");
    }
    const payloadLength = frame.readUInt16BE(6);
    if (frame.length !== FRAME_OVERHEAD + payloadLength) {
        throw new Error("Expected exactly one complete TSCG-B frame.");
    }

    const payloadEnd = HEADER_SIZE + payloadLength;
    const storedCrc = frame.readUInt32BE(payloadEnd);
    if (crc32(frame.subarray(0, payloadEnd)) !== storedCrc) {
        throw new Error("CRC32 check failed.");
    }
    const digestStart = payloadEnd + CRC32_SIZE;
    const digest = createHash("sha256").update(frame.subarray(0, digestStart)).digest();
    if (!digest.equals(frame.subarray(digestStart))) {
        throw new Error("SHA-256 check failed.");
    }

    // Keep a leading BOM as payload data, like Python's strict UTF-8 decoder.
    const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true })
        .decode(frame.subarray(HEADER_SIZE, payloadEnd));
    return {
        payloadLength,
        crc32: storedCrc.toString(16).padStart(8, "0"),
        sha256: digest.toString("hex"),
        text,
    };
}

module.exports = { decodeFrame, MAX_FRAME_SIZE };
