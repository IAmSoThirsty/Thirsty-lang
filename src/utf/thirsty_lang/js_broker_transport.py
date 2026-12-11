"""Bounded private data transport for one verified Node launch."""

import json
from collections.abc import Callable
from io import BytesIO, StringIO
from struct import Struct
from textwrap import indent
from typing import BinaryIO, TextIO

from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED, JSON_WIRE_LIMIT

REQUEST = Struct(">I")
REPLY = Struct(">BII")


def serve_session(
    stdin: BinaryIO,
    stdout: BinaryIO,
    serve: Callable[[BinaryIO, BinaryIO, TextIO], int],
) -> int:
    """Frame independent broker calls and retire the session on a terminal result."""
    while header := stdin.read(REQUEST.size):
        if len(header) != REQUEST.size:
            return 1
        (length,) = REQUEST.unpack(header)
        if not 0 < length <= JSON_WIRE_LIMIT:
            return 1
        payload = stdin.read(length)
        if len(payload) != length:
            return 1

        output = BytesIO()
        diagnostics = StringIO()
        status = serve(BytesIO(payload), output, diagnostics)
        result = output.getvalue()
        error = diagnostics.getvalue().encode("utf-8", errors="replace")
        if (
            type(status) is not int
            or not 0 <= status <= 255
            or len(result) > JSON_WIRE_LIMIT
            or len(error) > JSON_WIRE_LIMIT
        ):
            return 1
        stdout.write(REPLY.pack(status, len(result), len(error)))
        stdout.write(result)
        stdout.write(error)
        stdout.flush()
        if status not in (0, GUEST_OPERATION_FAILED):
            return 0
    return 0


# The main thread waits synchronously, as it did for spawnSync. This worker
# uses ordinary asynchronous pipes and has exactly one outstanding request.
_WORKER_SOURCE = r"""
'use strict';
const {spawn} = require('node:child_process');
const {workerData} = require('node:worker_threads');
const {port, ready, python, args, limit} = workerData;
const signal = new Int32Array(ready);
const child = spawn(python, args, {
  stdio: ['pipe', 'pipe', 'ignore'],
  windowsHide: true,
});
let failed = false;
child.on('error', () => { failed = true; });
child.stdin.on('error', () => { failed = true; });
const closed = new Promise(resolve => child.once('close', resolve));
const chunks = child.stdout[Symbol.asyncIterator]();
let chunk = Buffer.alloc(0), offset = 0;
let busy = false;
let closing = false;

async function receive(length) {
  const bytes = Buffer.allocUnsafe(length);
  let copied = 0;
  while (copied < length) {
    if (offset === chunk.length) {
      const next = await chunks.next();
      if (next.done) throw new Error('Truncated private broker frame');
      chunk = next.value;
      offset = 0;
    }
    const count = Math.min(length - copied, chunk.length - offset);
    chunk.copy(bytes, copied, offset, offset + count);
    offset += count;
    copied += count;
  }
  return bytes;
}

function send(frame) {
  return new Promise((resolve, reject) => {
    child.stdin.write(frame, error => error ? reject(error) : resolve());
  });
}

function finish(result) {
  busy = false;
  port.postMessage(result);
  Atomics.store(signal, 0, 1);
  Atomics.notify(signal, 0);
}

async function exchange(input) {
  try {
    if (failed || child.exitCode !== null || input.length === 0 || input.length > limit) {
      throw new Error('Private broker unavailable');
    }
    const frame = Buffer.allocUnsafe(4 + input.length);
    frame.writeUInt32BE(input.length);
    frame.set(input, 4);
    await send(frame);
    const header = await receive(9);
    const outLength = header.readUInt32BE(1);
    const errLength = header.readUInt32BE(5);
    if (outLength > limit || errLength > limit) throw new Error('Oversized private broker frame');
    const stdout = await receive(outLength);
    const stderr = await receive(errLength);
    finish({status: header[0], stdout, stderr});
  } catch {
    failed = true;
    child.stdin.destroy();
    finish({error: true});
  }
}

function stop() {
  if (closing) return;
  closing = true;
  child.stdin.end();
  void closed.then(() => port.close());
}

port.on('close', stop);
port.on('message', input => {
  if (closing || busy) return;
  if (input === null) {
    stop();
  } else {
    busy = true;
    void exchange(input);
  }
});
"""


_BOOTSTRAP_BODY = (
    f"const privateBrokerLimit = {JSON_WIRE_LIMIT};\n"
    f"const privateBrokerWorker = {json.dumps(_WORKER_SOURCE)};\n"
    + r"""
const childProcesses = require('node:child_process');
const {Worker, MessageChannel, receiveMessageOnPort} = require('node:worker_threads');
let privateBrokerSession;
const privateBrokerArgs = ['-I', '-B', '-m', 'utf.thirsty_lang.js_policy', '--private-json'];

function startPrivateBroker(python) {
  const {port1, port2} = new MessageChannel();
  const ready = new SharedArrayBuffer(4);
  try {
    const worker = new Worker(privateBrokerWorker, {
      eval: true,
      workerData: {
        port: port2, ready, python, limit: privateBrokerLimit,
        args: [...privateBrokerArgs.slice(0, -1), '--private-session'],
      },
      transferList: [port2],
    });
    worker.on('error', () => port1.close());
    return {port: port1, signal: new Int32Array(ready)};
  } catch (error) {
    port1.close();
    port2.close();
    throw error;
  }
}

function brokerSpawnSync(command, args, options) {
  if (command !== process.env.THIRSTY_JS_PYTHON || !Array.isArray(args) ||
      args.length !== privateBrokerArgs.length ||
      !args.every((arg, index) => arg === privateBrokerArgs[index])) {
    return childProcesses.spawnSync(command, args, options);
  }
  // Match the verified private JSON ABI. All other subprocess launches retain
  // their existing behavior, including stdout's direct publication channel.
  if (!options || options.maxBuffer !== privateBrokerLimit ||
      options.windowsHide !== true || !Buffer.isBuffer(options.input) ||
      options.input.length === 0 || options.input.length > privateBrokerLimit ||
      !Array.isArray(options.stdio) || options.stdio.length !== 3 ||
      !options.stdio.every(stream => stream === 'pipe') ||
      Object.keys(options).length !== 4) {
    return {error: true};
  }
  try {
    privateBrokerSession ??= startPrivateBroker(command);
    const {port, signal} = privateBrokerSession;
    Atomics.store(signal, 0, 0);
    port.postMessage(options.input);
    // The verified launcher's deadline owns this wait and the entire process tree.
    while (Atomics.load(signal, 0) === 0) Atomics.wait(signal, 0, 0);
    const result = receiveMessageOnPort(port)?.message;
    if (!result || result.error) return {error: true};
    return {
      status: result.status,
      stdout: Buffer.from(result.stdout),
      stderr: Buffer.from(result.stderr),
    };
  } catch {
    return {error: true};
  }
}

const programChildProcesses = Object.create(childProcesses, {
  spawnSync: {value: brokerSpawnSync},
});

function closePrivateBroker() {
  if (privateBrokerSession) {
    try {
      privateBrokerSession.port.postMessage(null);
    } finally {
      privateBrokerSession.port.close();
    }
  }
}

return {childProcesses: programChildProcesses, close: closePrivateBroker};
"""
)

BROKER_BOOTSTRAP = (
    "const privateBroker = (() => {\n" + indent(_BOOTSTRAP_BODY, "  ") + "})();\n"
)
