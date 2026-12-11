"""Own and reap one fixed network adapter process per admitted operation."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from time import monotonic

_SYSTEM_ROOT = os.environ.get("SystemRoot") if os.name == "nt" else None


def run_worker(
    script: str,
    payload: bytes,
    *,
    label: str,
    timeout_ms: int,
    output_limit: int,
    checkpoint: Callable[[], None] | None,
) -> bytes:
    """Lend a fixed worker its request only after the host checkpoint."""
    deadline = monotonic() + timeout_ms / 1000
    if checkpoint is not None:
        checkpoint()
    path = Path(script).resolve()
    # Launch the actual interpreter so cancellation owns the real worker.
    python = getattr(sys, "_base_executable", None) or sys.executable
    env = {"SystemRoot": _SYSTEM_ROOT} if _SYSTEM_ROOT else {}
    try:
        worker = subprocess.Popen(
            [python, "-I", "-B", str(path)],
            cwd=path.parent,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        raise ValueError(f"{label} failed") from None
    with worker:
        message: bytes | None = b"\x01" + payload
        try:
            while True:
                if checkpoint is not None:
                    checkpoint()
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"{label} timed out")
                try:
                    output, _ = worker.communicate(
                        message, timeout=min(0.05, remaining)
                    )
                except subprocess.TimeoutExpired:
                    message = None
                    continue
                break
            if checkpoint is not None:
                checkpoint()
            if monotonic() >= deadline:
                raise TimeoutError(f"{label} timed out")
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate()
        if worker.returncode or len(output) > output_limit:
            raise ValueError(f"{label} failed")
    return output
