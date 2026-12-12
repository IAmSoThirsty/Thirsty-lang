"""Own and reap one fixed network adapter process per admitted operation."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from time import monotonic
from typing import IO

_SYSTEM_ROOT = os.environ.get("SystemRoot") if os.name == "nt" else None


def _write_request(pipe: IO[bytes], payload: bytes) -> None:
    with suppress(BrokenPipeError), pipe:
        pipe.write(b"\x01")
        pipe.write(payload)
        pipe.flush()


def _read_reply(pipe: IO[bytes], limit: int) -> bytes:
    with pipe:
        return pipe.read(limit + 1)


def launch_worker(script: str) -> subprocess.Popen[bytes]:
    """Open the fixed adapter without inheriting guest-controlled worker variables."""
    path = Path(script).resolve()
    # Launch the actual interpreter so cancellation owns the real worker.
    python = getattr(sys, "_base_executable", None) or sys.executable
    env = {"SystemRoot": _SYSTEM_ROOT} if _SYSTEM_ROOT else {}
    return subprocess.Popen(
        [python, "-I", "-B", str(path)],
        cwd=path.parent,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def run_worker(
    script: str,
    payload: bytes,
    *,
    label: str,
    timeout_ms: int,
    output_limit: int,
    checkpoint: Callable[[], None] | None,
) -> bytes:
    """Send one admitted request and bound the wait and both pipe operations."""
    deadline = monotonic() + timeout_ms / 1000
    if checkpoint is not None:
        checkpoint()
    try:
        worker = launch_worker(script)
    except OSError:
        raise ValueError(f"{label} failed") from None
    with worker, ThreadPoolExecutor(max_workers=2) as pipes:
        try:
            assert worker.stdin is not None and worker.stdout is not None
            if checkpoint is not None:
                checkpoint()
            if monotonic() >= deadline:
                raise TimeoutError(f"{label} timed out")
            received = pipes.submit(_read_reply, worker.stdout, output_limit)
            sent = pipes.submit(_write_request, worker.stdin, payload)
            while True:
                if checkpoint is not None:
                    checkpoint()
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"{label} timed out")
                try:
                    worker.wait(timeout=min(0.05, remaining))
                except subprocess.TimeoutExpired:
                    continue
                break
        finally:
            if worker.poll() is None:
                worker.kill()
            worker.wait()
        if checkpoint is not None:
            checkpoint()
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError(f"{label} timed out")
        try:
            sent.result(timeout=remaining)
            output = received.result(timeout=max(0, deadline - monotonic()))
        except TimeoutError:
            raise TimeoutError(f"{label} timed out") from None
        except OSError:
            raise ValueError(f"{label} failed") from None
        if checkpoint is not None:
            checkpoint()
        if monotonic() >= deadline:
            raise TimeoutError(f"{label} timed out")
        if worker.returncode or len(output) > output_limit:
            raise ValueError(f"{label} failed")
    return output
