"""Verified code handoff, private data calls, and bounded Node stdin."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from utf.thirsty_lang.js_broker_transport import BROKER_BOOTSTRAP
from utf.thirsty_lang.js_process import run_with_deadline
from utf.thirsty_lang.stdin_input import STDIN_LINE_LIMIT

STDIN_MARKER = "// Thirsty-Lang requires governed stdin"


def uses_stdin(verified_source: str) -> bool:
    """Read the compiler-owned marker in reconstructed, trusted source."""
    return f"\n{STDIN_MARKER}\n" in verified_source


def launch_with_stdin(
    node: str,
    code: bytes,
    env: dict[str, str],
    timeout: float,
    *,
    max_stdin_bytes: int,
    debugger_endpoint: str | None = None,
) -> int:
    """Publish a private copy after the child is inside deadline containment."""
    with TemporaryDirectory(prefix="thirsty-node-stdin-") as directory:
        pending = Path(directory) / "pending.js"
        published = Path(directory) / "program.js"
        pending.write_bytes(code)
        bootstrap = _BOOTSTRAP
        debugger_arguments: list[str] = []
        if debugger_endpoint is not None:
            from utf.thirsty_lang.node_debugger import debugger_bootstrap

            bootstrap = _HANDOFF_BOOTSTRAP + debugger_bootstrap()
            debugger_arguments.append(debugger_endpoint)
        return run_with_deadline(
            [
                node,
                "--input-type=commonjs",
                "--eval",
                bootstrap,
                "--",
                str(published),
                str(len(code)),
                hashlib.sha256(code).hexdigest(),
                str(max_stdin_bytes),
                *debugger_arguments,
            ],
            None,
            env,
            timeout,
            publication=(pending, published),
        )


_HANDOFF_BOOTSTRAP = r"""
'use strict';
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const {compileFunction} = require('node:vm');
const [path, size, digest, stdinAllowance] = process.argv.slice(1);
function loadVerified() {
  // The launcher publishes this copy only after installing process containment.
  const wait = new Int32Array(new SharedArrayBuffer(4));
  let fd;
  for (;;) {
    try {
      fd = fs.openSync(path, fs.constants.O_RDONLY | (fs.constants.O_NONBLOCK ?? 0));
      break;
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      Atomics.wait(wait, 0, 0, 5);
    }
  }
  try {
    const length = Number(size);
    if (!Number.isSafeInteger(length) || length < 0) throw new Error('Invalid size');
    if (!fs.fstatSync(fd).isFile()) throw new Error('Expected regular handoff file');
    const bytes = Buffer.alloc(length + 1);
    let offset = 0;
    while (offset < bytes.length) {
      const n = fs.readSync(fd, bytes, offset, bytes.length - offset, null);
      if (!n) break;
      offset += n;
    }
    if (offset !== length || createHash('sha256').update(bytes.subarray(0, offset)).digest('hex') !== digest) {
      throw new Error('Handoff bytes differ');
    }
    return bytes.subarray(0, offset).toString('utf8');
  } finally {
    fs.closeSync(fd);
  }
}
let source;
let stdinBytesLeft;
try {
  source = loadVerified();
  if (!/^[0-9]+$/.test(stdinAllowance)) throw new Error('Invalid stdin allowance');
  stdinBytesLeft = BigInt(stdinAllowance);
} catch {
  console.error('Verified Node program handoff failed');
  process.exit(1);
}
function stopInput(reason) {
  try {
    fs.writeSync(2, 'execution stopped: ' + reason + '\n');
  } finally {
    process.exit(1);
  }
}
// Governed code checks TARL before asking fs to read one byte from fd 0.
// Apply the launch limit here so an already signed program keeps its bytes.
const programFs = Object.create(fs, {
  readSync: {value(fd, ...args) {
    if (fd !== 0) return fs.readSync(fd, ...args);
    if (args[2] !== 1) stopInput('unexpected governed stdin read size');
    if (stdinBytesLeft === 0n) stopInput('stdin byte limit exceeded');
    const consumed = fs.readSync(fd, ...args);
    stdinBytesLeft -= BigInt(consumed);
    return consumed;
  }},
});
"""
_HANDOFF_BOOTSTRAP += BROKER_BOOTSTRAP + r"""
function programRequire(name) {
  if (name === 'node:fs') return programFs;
  if (name === 'node:child_process') return privateBroker.childProcesses;
  return require(name);
}
const filename = 'verified-thirsty-program.js';
function executeVerified() {
  try {
    compileFunction(source, ['require'], {filename})(programRequire);
  } finally {
    privateBroker.close();
  }
}
"""

_BOOTSTRAP = _HANDOFF_BOOTSTRAP + "\nexecuteVerified();\n"

STDIN_RUNTIME = f"const __stdinLineLimit = {STDIN_LINE_LIMIT};\n" + r"""
const {readSync: __readStdinByte} = require('node:fs');
let __stdinLineFailed = false;
function __sip(loc) {
  if (__pure) throw new Error('Input effects are not allowed in a pure module');
  __broker('check-read-stdin');
  if (__stdinLineFailed) throw new Error(loc + ': stdin is unavailable after an oversized line');
  const line = Buffer.alloc(__stdinLineLimit + 1);
  let offset = 0;
  for (;;) {
    __step(loc);
    // Do not consume a byte from the following line before its own TARL check.
    const read = __readStdinByte(0, line, offset, 1, null);
    if (read === 0) {
      if (offset === 0) throw new Error(loc + ': end of stdin');
      break;
    }
    if (line[offset] === 10) {
      if (offset > 0 && line[offset - 1] === 13) --offset;
      break;
    }
    if (++offset > __stdinLineLimit) {
      __stdinLineFailed = true;
      throw new RangeError(loc + ': stdin line exceeds the byte limit');
    }
  }
  try {
    return new TextDecoder('utf-8', {fatal: true, ignoreBOM: true}).decode(line.subarray(0, offset));
  } catch {
    throw new TypeError(loc + ': stdin line is not valid UTF-8');
  }
}
"""
