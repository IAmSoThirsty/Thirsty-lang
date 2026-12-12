"""Private, same-machine operator controls for a verified Node run."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from contextlib import closing
from multiprocessing.connection import Listener
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from utf.thirsty_lang.source_diagnostics import DebugSite

_MAX_SITES = 65_536


def _listener(endpoint: str):
    if os.name != "nt":
        return Listener(endpoint, family="AF_UNIX")

    import _winapi

    # CPython exposes these Windows-only definitions at runtime. Typeshed omits both.
    from multiprocessing.connection import (  # type: ignore[attr-defined]
        BUFSIZE,
        PipeListener,
    )

    class LocalPipe(PipeListener):
        def _new_handle(self, first=False):
            flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
            if first:
                flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
            # CPython's PipeListener otherwise permits remote SMB clients.
            local_only = 0x00000008  # PIPE_REJECT_REMOTE_CLIENTS
            return _winapi.CreateNamedPipe(
                self._address,
                flags,
                _winapi.PIPE_TYPE_MESSAGE | _winapi.PIPE_READMODE_MESSAGE | local_only,
                _winapi.PIPE_UNLIMITED_INSTANCES,
                BUFSIZE,
                BUFSIZE,
                _winapi.NMPWAIT_WAIT_FOREVER,
                _winapi.NULL,
            )

    return LocalPipe(endpoint)


def _controller(directory: Path, endpoint: str, commands: Path | None) -> None:
    sites: list[DebugSite] = json.loads((directory / "sites.json").read_text("utf-8"))
    # The operator helper can start without importing the language runtime.
    controls = run_path(str(Path(__file__).with_name("source_debugger.py")))
    stream = (
        controls["read_commands"](commands) if commands else controls["open_console"]()
    )
    with stream, closing(_listener(endpoint)) as listener:
        debugger = controls["SourceDebugger"](
            stream, sys.stderr, interactive=commands is None
        )
        (directory / "ready").touch()
        with closing(listener.accept()) as connection:
            connection.send_bytes(
                json.dumps([site[:2] for site in sites], separators=(",", ":")).encode()
                + b"\n"
            )
            while True:
                try:
                    request = connection.recv_bytes(16)
                except EOFError:
                    return
                if not request.isdigit() or (index := int(request)) >= len(sites):
                    raise ValueError("Invalid Node debugger statement")
                if not debugger.before_statement(*sites[index][2:]):
                    connection.send_bytes(b'{"stop":true}\n')
                    return
                selection = debugger.breakpoint_selection()
                enabled = (
                    None
                    if selection is None
                    else [
                        index
                        for index, (_, _, source, line, _) in enumerate(sites)
                        if (source, line) in selection
                    ]
                )
                connection.send_bytes(
                    json.dumps({"enable": enabled}, separators=(",", ":")).encode()
                    + b"\n"
                )


def launch_debugged_node(
    node: str,
    code: bytes,
    env: dict[str, str],
    timeout: float,
    *,
    max_stdin_bytes: int,
    sites: list[DebugSite],
    commands: Path | None,
) -> int:
    """Keep terminal reads in a supervised helper outside the guest process."""
    from utf.thirsty_lang.js_stdin import launch_with_stdin

    if len(sites) > _MAX_SITES:
        raise ValueError(f"Node debugger supports up to {_MAX_SITES} statement sites")
    with TemporaryDirectory(prefix="thirsty-debug-") as root:
        directory = Path(root).resolve()
        endpoint = (
            r"\\.\pipe\thirsty-debug-" + secrets.token_hex(24)
            if os.name == "nt"
            else str(directory / "control.sock")
        )
        (directory / "sites.json").write_text(json.dumps(sites), encoding="utf-8")
        args = [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).resolve()),
            root,
            endpoint,
        ]
        if commands is not None:
            args.append(str(commands.resolve()))
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, env=env) as controller:
            try:
                deadline = monotonic() + timeout
                while not (directory / "ready").is_file():
                    if controller.poll() is not None:
                        raise ValueError(
                            "Node debugger could not open its operator input"
                        )
                    if monotonic() >= deadline:
                        raise ValueError(
                            "execution stopped: Node debugger startup deadline exceeded"
                        )
                    sleep(0.01)
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise ValueError(
                        "execution stopped: Node debugger startup deadline exceeded"
                    )
                status = launch_with_stdin(
                    node,
                    code,
                    env,
                    remaining,
                    max_stdin_bytes=max_stdin_bytes,
                    debugger_endpoint=endpoint,
                )
                return status if status in (0, 2) else 1
            finally:
                if controller.poll() is None:
                    controller.kill()


if __name__ == "__main__":
    try:
        _controller(
            Path(sys.argv[1]),
            sys.argv[2],
            Path(sys.argv[3]) if len(sys.argv) > 3 else None,
        )
    except (OSError, ValueError, KeyboardInterrupt) as error:
        print(f"Node debugger: {error}", file=sys.stderr)
        raise SystemExit(1) from None


_DEBUG_MAIN = r"""
const {Worker} = require('node:worker_threads');
const control = new Worker(/*WORKER*/, {
  eval: true,
  workerData: {endpoint: process.argv[5], filename},
  env: {},
});
control.once('error', () => {
  console.error('execution stopped: Node debugger disconnected');
  process.exitCode = 1;
});
control.once('message', () => {
  try {
    executeVerified();
  } finally {
    control.terminate();
  }
});
"""

_INSPECTOR_WORKER = r"""'use strict';
const {Session} = require('node:inspector');
const {createConnection} = require('node:net');
const {writeSync} = require('node:fs');
const {workerData, parentPort} = require('node:worker_threads');
const control = createConnection(workerData.endpoint);
process.on('uncaughtException', () => stop('Node debugger failed'));
process.on('unhandledRejection', () => stop('Node debugger failed'));
const session = new Session();
const active = new Map();
const ids = new Map();
let coordinates;
let paused = false;
let pending = Buffer.alloc(0);

function stop(reason) {
  try {
    writeSync(2, 'execution stopped: ' + reason + '\n');
  } finally {
    process.kill(process.pid, 'SIGKILL');
  }
}
function post(method, args = {}) {
  return new Promise((resolve, reject) =>
    session.post(method, args, (error, result) => error ? reject(error) : resolve(result)));
}
async function select(indices) {
  const requested = new Set(indices ?? coordinates.keys());
  for (const [site, id] of active) {
    if (requested.has(site)) continue;
    await post('Debugger.removeBreakpoint', {breakpointId: id});
    active.delete(site);
    ids.delete(id);
  }
  for (const site of requested) {
    if (active.has(site)) continue;
    const [lineNumber, columnNumber] = coordinates[site];
    const {breakpointId} = await post('Debugger.setBreakpointByUrl',
      {url: workerData.filename, lineNumber, columnNumber});
    active.set(site, breakpointId);
    ids.set(breakpointId, site);
  }
}
async function receive(message) {
  if (coordinates === undefined) {
    coordinates = message;
    session.connectToMainThread();
    session.on('Debugger.paused', ({params}) => {
      const hits = params.hitBreakpoints.filter(id => ids.has(id));
      if (paused || hits.length !== 1) return stop('invalid Node debugger pause');
      const site = ids.get(hits[0]);
      const frame = Buffer.from(String(site), 'ascii');
      paused = true;
      if (process.platform === 'win32') {
        control.write(frame);
      } else {
        const prefix = Buffer.alloc(4);
        prefix.writeUInt32BE(frame.length);
        control.write(Buffer.concat([prefix, frame]));
      }
    });
    await post('Debugger.enable');
    await select(null);
    parentPort.postMessage('ready');
    return;
  }
  if (!paused) return stop('unexpected Node debugger response');
  if (message.stop === true) return stop('cancelled');
  if (message.enable !== null && !Array.isArray(message.enable)) {
    return stop('invalid Node debugger response');
  }
  await select(message.enable);
  paused = false;
  await post('Debugger.resume');
}
control.on('data', data => {
  pending = Buffer.concat([pending, data]);
  if (pending.length > 2_000_000) return stop('Node debugger response too large');
  const prefix = process.platform === 'win32' ? 0 : 4;
  if (pending.length < prefix) return;
  const end = prefix === 0 ? pending.indexOf(10) + 1 : prefix + pending.readUInt32BE(0);
  if (!end || pending.length < end) return;
  const frame = pending.subarray(prefix, end);
  pending = pending.subarray(end);
  try {
    receive(JSON.parse(frame.toString('utf8'))).catch(() => stop('Node debugger setup failed'));
  } catch {
    stop('invalid Node debugger response');
  }
});
control.on('error', () => stop('Node debugger disconnected'));
control.on('end', () => stop('Node debugger disconnected'));
"""


def debugger_bootstrap() -> str:
    return _DEBUG_MAIN.replace("/*WORKER*/", json.dumps(_INSPECTOR_WORKER))
