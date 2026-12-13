"""Separate bounded data and stdout broker sessions for one verified Node launch."""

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
const {port, ready, python, args, limit, publication} = workerData;
const signal = new Int32Array(ready);
const child = spawn(python, args, {
  stdio: publication ? ['pipe', 'inherit', 'ignore', 'pipe'] : ['pipe', 'pipe', 'ignore'],
  windowsHide: true,
});
let failed = false;
child.on('error', () => { failed = true; });
child.stdin.on('error', () => { failed = true; });
const closed = new Promise(resolve => child.once('close', resolve));
const control = publication ? child.stdio[3] : child.stdout;
const chunks = control[Symbol.asyncIterator]();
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
    if (publication && (outLength !== 0 || ![0, 1, 2, 124].includes(header[0]) ||
        (header[0] === 0 && errLength !== 0))) throw new Error('Invalid stdout acknowledgment');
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
    f"const privateBrokerWorker = {json.dumps(_WORKER_SOURCE)};\n" + r"""
const childProcesses = require('node:child_process');
const {Worker, MessageChannel, receiveMessageOnPort} = require('node:worker_threads');
let privateBrokerSession, stdoutBrokerSession;
const brokerArgs = ['-I', '-B', '-m', 'utf.thirsty_lang.js_policy'];

function startPrivateBroker(python, publication) {
  const {port1, port2} = new MessageChannel();
  const ready = new SharedArrayBuffer(4);
  try {
    const worker = new Worker(privateBrokerWorker, {
      eval: true,
      workerData: {
        port: port2, ready, python, limit: privateBrokerLimit,
        publication,
        args: [...brokerArgs, publication ? '--stdout-session' : '--private-session'],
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
  const direct = Array.isArray(args) && args.length === brokerArgs.length;
  if (command !== process.env.THIRSTY_JS_PYTHON || !Array.isArray(args) ||
      !brokerArgs.every((arg, i) => arg === args[i]) ||
      (!direct && (args.length !== brokerArgs.length + 1 || args[brokerArgs.length] !== '--private-json'))) {
    return childProcesses.spawnSync(command, args, options);
  }
  if (!options || options.maxBuffer !== privateBrokerLimit ||
      options.windowsHide !== true || !Buffer.isBuffer(options.input) ||
      options.input.length === 0 || !Array.isArray(options.stdio) ||
      options.stdio.length !== 3 || Object.keys(options).length !== 4) {
    return {error: true};
  }
  try {
    let output = 'pipe';
    if (direct) {
      // Other direct operations and records larger than the framing limit
      // keep their original one-shot transport. Never retry a submitted frame.
      if (options.input.length > privateBrokerLimit) {
        return childProcesses.spawnSync(command, args, options);
      }
      const op = JSON.parse(options.input.toString('utf8')).op;
      if (op !== 'check-write' && op !== 'write') {
        return childProcesses.spawnSync(command, args, options);
      }
      if (op === 'write') output = 'inherit';
    }
    if (options.input.length > privateBrokerLimit || options.stdio[0] !== 'pipe' ||
        options.stdio[1] !== output || options.stdio[2] !== 'pipe') return {error: true};
    const {port, signal} = direct
      ? (stdoutBrokerSession ??= startPrivateBroker(command, true))
      : (privateBrokerSession ??= startPrivateBroker(command, false));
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
  for (const session of [privateBrokerSession, stdoutBrokerSession]) {
    if (!session) continue;
    try {
      session.port.postMessage(null);
    } finally {
      session.port.close();
    }
  }
}

return {childProcesses: programChildProcesses, close: closePrivateBroker};
"""
)

BROKER_BOOTSTRAP = (
    "const privateBroker = (() => {\n" + indent(_BOOTSTRAP_BODY, "  ") + "})();\n"
)
