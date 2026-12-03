"""Lifecycle of an ordinary governed Node run and its synchronous broker."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, suppress
from pathlib import Path
from time import monotonic_ns, sleep
from typing import IO

from utf.thirsty_lang.execution import ExecutionError


def _send_program(pipe: IO[bytes], code: bytes) -> None:
    with suppress(BrokenPipeError), pipe:
        pipe.write(code)
        pipe.flush()


def _remaining_seconds(deadline: int) -> float:
    return max(0, min(deadline - monotonic_ns(), 86400 * 10**9)) / 10**9


def run_with_deadline(
    command: list[str],
    code: bytes | None,
    env: dict[str, str],
    timeout: float,
    *,
    publication: tuple[Path, Path] | None = None,
) -> int:
    """Keep the deadline independent of blocked program input and broker calls."""
    if (code is None) == (publication is None):
        raise ValueError("Node launch requires exactly one program transport")
    numerator, denominator = timeout.as_integer_ratio()
    deadline = monotonic_ns() + (numerator * 10**9 + denominator - 1) // denominator
    child_env = {**env, "THIRSTY_JS_DEADLINE_NS": str(deadline)}
    with (
        ThreadPoolExecutor(max_workers=1) as sender,
        subprocess.Popen(
            command,
            stdin=subprocess.PIPE if code is not None else None,
            env=child_env,
            start_new_session=sys.platform != "win32",
        ) as process,
    ):
        written = None
        close_job = None
        owns_group = True
        try:
            # Assign the child to the Windows Job Object before making the
            # verified program available to it.
            if sys.platform == "win32":
                close_job = _assign_windows_job(process.pid)
            if monotonic_ns() >= deadline:
                raise subprocess.TimeoutExpired(command, timeout)
            if publication is not None:
                os.replace(*publication)
            else:
                assert process.stdin is not None and code is not None
                written = sender.submit(_send_program, process.stdin, code)
            if sys.platform == "win32":
                while (remaining := _remaining_seconds(deadline)) > 0:
                    try:
                        process.wait(timeout=remaining)
                        break
                    except subprocess.TimeoutExpired:
                        continue
                else:
                    raise subprocess.TimeoutExpired(command, timeout)
            elif not _observe_exit(process.pid, deadline):
                raise subprocess.TimeoutExpired(command, timeout)
        except ChildProcessError as exc:
            owns_group = False
            raise ExecutionError("Node child was reaped outside its launcher") from exc
        except subprocess.TimeoutExpired as exc:
            raise ExecutionError("execution stopped: Node deadline exceeded") from exc
        finally:
            if sys.platform != "win32":
                if owns_group:
                    # Observe exit without reaping. The child still reserves
                    # its PID until the launcher has signaled the entire group.
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
            else:
                job_closed = False
                try:
                    if close_job is not None:
                        close_job()
                        job_closed = True
                finally:
                    if not job_closed and process.returncode is None:
                        process.kill()
            status = process.wait()
        # Wait for the writer after teardown, when every descendant holding a
        # copy of stdin has been stopped. A closed reader unblocks a pipe write.
        if written is not None:
            try:
                written.result(timeout=_remaining_seconds(deadline))
            except TimeoutError as exc:
                raise ExecutionError(
                    "execution stopped: Node deadline exceeded"
                ) from exc
        return status


if sys.platform != "win32":

    def _observe_exit(pid: int, deadline: int) -> bool:
        if sys.platform == "darwin":
            import select

            with closing(select.kqueue()) as queue:
                watch = select.kevent(
                    pid,
                    filter=select.KQ_FILTER_PROC,
                    flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                    fflags=select.KQ_NOTE_EXIT,
                )
                try:
                    events = queue.control([watch], 1, 0)
                except ProcessLookupError:
                    # The child can exit before registration. It is unreaped.
                    return True
                while not events and (remaining := _remaining_seconds(deadline)) > 0:
                    events = queue.control(None, 1, remaining)
                return bool(events)
        while (remaining := _remaining_seconds(deadline)) > 0:
            if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                return True
            sleep(min(remaining, 0.01))
        return False


if sys.platform == "win32":
    import ctypes as c
    from ctypes import wintypes as w

    class _BasicLimits(c.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", c.c_longlong),
            ("PerJobUserTimeLimit", c.c_longlong),
            ("LimitFlags", w.DWORD),
            ("MinimumWorkingSetSize", c.c_size_t),
            ("MaximumWorkingSetSize", c.c_size_t),
            ("ActiveProcessLimit", w.DWORD),
            ("Affinity", c.c_size_t),
            ("PriorityClass", w.DWORD),
            ("SchedulingClass", w.DWORD),
        ]

    class _ExtendedLimits(c.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", c.c_ulonglong * 6),
            ("ProcessMemoryLimit", c.c_size_t),
            ("JobMemoryLimit", c.c_size_t),
            ("PeakProcessMemoryUsed", c.c_size_t),
            ("PeakJobMemoryUsed", c.c_size_t),
        ]

    def _assign_windows_job(pid: int):
        api = c.WinDLL("kernel32", use_last_error=True)
        api.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
        api.CreateJobObjectW.restype = w.HANDLE
        api.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
        api.SetInformationJobObject.restype = w.BOOL
        api.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        api.OpenProcess.restype = w.HANDLE
        api.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        api.AssignProcessToJobObject.restype = w.BOOL
        api.CloseHandle.argtypes = [w.HANDLE]
        api.CloseHandle.restype = w.BOOL

        job = api.CreateJobObjectW(None, None)
        if not job:
            raise c.WinError(c.get_last_error())
        try:
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
            if not api.SetInformationJobObject(
                job, 9, c.byref(limits), c.sizeof(limits)
            ):
                raise c.WinError(c.get_last_error())
            child = api.OpenProcess(
                0x0100 | 0x0001, False, pid
            )  # SET_QUOTA | TERMINATE
            if not child:
                raise c.WinError(c.get_last_error())
            try:
                if not api.AssignProcessToJobObject(job, child):
                    raise c.WinError(c.get_last_error())
            finally:
                api.CloseHandle(child)
        except BaseException:
            api.CloseHandle(job)
            raise

        def close() -> None:
            if not api.CloseHandle(job):
                raise c.WinError(c.get_last_error())

        return close
