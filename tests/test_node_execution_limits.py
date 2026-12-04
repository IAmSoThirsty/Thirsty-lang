"""Ordinary governed Node limits cover program delivery and broker lifetime."""

import io
import json
import os
import sys
from time import monotonic, sleep

import pytest

from utf.thirsty_lang import js_policy
from utf.thirsty_lang.execution import ExecutionError
from utf.thirsty_lang.js_process import run_with_deadline


def test_deadline_kills_the_broker_descendant(tmp_path):
    ready = tmp_path / "ready"
    permit = tmp_path / "permit"
    late = tmp_path / "late-write"
    descendant = f"""
from pathlib import Path
from time import monotonic, sleep

Path({str(ready)!r}).touch()
end = monotonic() + 30
while monotonic() < end:
    if Path({str(permit)!r}).exists():
        Path({str(late)!r}).touch()
        break
    sleep(0.01)
"""
    program = (
        "import subprocess, sys\n"
        f"subprocess.run([sys.executable, '-I', '-B', '-c', {descendant!r}])\n"
    )
    with pytest.raises(ExecutionError, match="Node deadline exceeded"):
        run_with_deadline(
            [sys.executable, "-I", "-B", "-"], program.encode(), dict(os.environ), 5
        )

    assert ready.exists(), "deadline expired before the descendant was present"
    permit.touch()
    until = monotonic() + 0.5
    while monotonic() < until and not late.exists():
        sleep(0.01)
    assert not late.exists()


def test_early_main_exit_closes_descendants_and_their_stdin(tmp_path):
    ready = tmp_path / "ready"
    permit = tmp_path / "permit"
    late = tmp_path / "late-write"
    descendant = f"""
from pathlib import Path
from time import monotonic, sleep

Path({str(ready)!r}).touch()
end = monotonic() + 20
while monotonic() < end:
    if Path({str(permit)!r}).exists():
        Path({str(late)!r}).touch()
        break
    sleep(0.01)
"""
    main = f"""
import os
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep

# Until the launcher releases the pipe this process cannot start a child.
assert os.read(0, 1) == b"x"
# The descendant inherits the pipe and keeps the remaining write blocked.
subprocess.Popen([sys.executable, "-I", "-B", "-c", {descendant!r}])
end = monotonic() + 5
while monotonic() < end and not Path({str(ready)!r}).exists():
    sleep(0.01)
raise SystemExit(7 if Path({str(ready)!r}).exists() else 8)
"""
    started = monotonic()
    try:
        assert (
            run_with_deadline(
                [sys.executable, "-I", "-B", "-c", main],
                b"x" * 1_000_000,
                dict(os.environ),
                8,
            )
            == 7
        )
        assert monotonic() - started < 12
    finally:
        permit.touch()
    until = monotonic() + 0.5
    while monotonic() < until and not late.exists():
        sleep(0.01)
    assert not late.exists()


def test_deadline_bounds_a_blocked_program_pipe(tmp_path):
    ready = tmp_path / "ready"
    without_stdin = (
        f"from pathlib import Path; Path({str(ready)!r}).touch(); "
        "from time import sleep; sleep(20)"
    )
    started = monotonic()
    with pytest.raises(ExecutionError, match="Node deadline exceeded"):
        run_with_deadline(
            [sys.executable, "-I", "-B", "-c", without_stdin],
            b"x" * 1_000_000,
            dict(os.environ),
            3,
        )
    assert ready.exists(), "deadline expired before the subprocess was active"
    assert monotonic() - started < 15


def test_deadline_during_policy_refuses_admitted_write(monkeypatch):
    monkeypatch.setenv("THIRSTY_JS_DEADLINE_NS", "100")
    ticks = iter((99, 100))
    monkeypatch.setattr(js_policy, "monotonic_ns", lambda: next(ticks))
    request = {
        "op": "write",
        "policy": "when true => ALLOW",
        "authority": "test",
        "text": "must not be published",
    }
    out, err = io.BytesIO(), io.StringIO()
    status = js_policy._serve(io.BytesIO(json.dumps(request).encode()), out, err)
    assert status == 124
    assert out.getvalue() == b""
    assert "Node deadline exceeded" in err.getvalue()
