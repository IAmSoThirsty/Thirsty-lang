"""Launch a language run inside an operating-system resource boundary."""

from __future__ import annotations

import ctypes as c
import mmap
import os
import sys
from contextlib import ExitStack
from math import ceil, inf, isfinite
from subprocess import list2cmdline
from time import monotonic


class ProcessDeadlineExceeded(TimeoutError):
    """The supervisor's wall-clock allowance expired."""


def run_contained(
    arguments: list[str],
    *,
    memory_bytes: int | None,
    wall_seconds: float | None,
) -> int:
    """Apply an operating-system resource boundary to an ordinary CLI run."""
    if not arguments or arguments[0] not in {"run", "run-js"}:
        raise ValueError("contain requires a run or run-js command")
    if memory_bytes is None and wall_seconds is None:
        raise ValueError("Choose --memory-bytes, --wall-seconds, or both")
    if memory_bytes is not None:
        if type(memory_bytes) is not int or not mmap.PAGESIZE <= memory_bytes <= c.c_size_t(-1).value:
            raise ValueError("--memory-bytes must fit SIZE_T and be at least one system page")
        memory_bytes -= memory_bytes % mmap.PAGESIZE
    if wall_seconds is not None and not (isfinite(wall_seconds) and wall_seconds > 0):
        raise ValueError("--wall-seconds must be positive and finite")
    deadline = None if wall_seconds is None else monotonic() + wall_seconds
    command = [
        sys.executable, "-I", "-B", "-u", "-X", "utf8", "-m", "utf.thirsty_lang.cli", *arguments,
    ]
    if sys.platform == "win32":
        return _run_windows_job(command, memory_bytes=memory_bytes, deadline=deadline)
    if sys.platform == "linux":
        from utf._contained_linux import LinuxContainmentDeadline, run_linux_contained

        try:
            return run_linux_contained(command, memory_bytes=memory_bytes, deadline=deadline)
        except LinuxContainmentDeadline as error:
            raise ProcessDeadlineExceeded(str(error)) from error
    raise OSError("OS containment requires Windows or a Linux systemd user service")


if sys.platform == "win32":
    import msvcrt
    from ctypes import wintypes as w

    from utf.thirsty_lang.process_lifecycle import _create_windows_job

    _ATTRIBUTE_HANDLE_LIST = 0x00020002
    _ATTRIBUTE_JOB_LIST = 0x0002000D
    _EXTENDED_STARTUPINFO_PRESENT = 0x00080000
    _STARTF_USESTDHANDLES = 0x00000100
    _DUPLICATE_SAME_ACCESS = 0x00000002
    _ERROR_INSUFFICIENT_BUFFER = 122
    _INVALID_HANDLE = c.c_void_p(-1).value
    _WAIT_OBJECT_0 = 0
    _WAIT_TIMEOUT = 258
    _INFINITE = 0xFFFFFFFF

    class _StartupInfo(c.Structure):
        _fields_ = [
            ("cb", w.DWORD),
            ("lpReserved", w.LPWSTR),
            ("lpDesktop", w.LPWSTR),
            ("lpTitle", w.LPWSTR),
            ("dwX", w.DWORD),
            ("dwY", w.DWORD),
            ("dwXSize", w.DWORD),
            ("dwYSize", w.DWORD),
            ("dwXCountChars", w.DWORD),
            ("dwYCountChars", w.DWORD),
            ("dwFillAttribute", w.DWORD),
            ("dwFlags", w.DWORD),
            ("wShowWindow", w.WORD),
            ("cbReserved2", w.WORD),
            ("lpReserved2", c.POINTER(w.BYTE)),
            ("hStdInput", w.HANDLE),
            ("hStdOutput", w.HANDLE),
            ("hStdError", w.HANDLE),
        ]

    class _StartupInfoEx(c.Structure):
        _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", c.c_void_p)]

    class _ProcessInformation(c.Structure):
        _fields_ = [
            ("hProcess", w.HANDLE),
            ("hThread", w.HANDLE),
            ("dwProcessId", w.DWORD),
            ("dwThreadId", w.DWORD),
        ]

    def _process_api() -> c.WinDLL:
        api = c.WinDLL("kernel32", use_last_error=True)
        pointer = c.c_void_p
        api.GetStdHandle.argtypes = [w.DWORD]
        api.GetStdHandle.restype = w.HANDLE
        api.GetCurrentProcess.argtypes = []
        api.GetCurrentProcess.restype = w.HANDLE
        api.DuplicateHandle.argtypes = [
            w.HANDLE, w.HANDLE, w.HANDLE, c.POINTER(w.HANDLE), w.DWORD, w.BOOL, w.DWORD,
        ]
        api.DuplicateHandle.restype = w.BOOL
        api.InitializeProcThreadAttributeList.argtypes = [
            pointer, w.DWORD, w.DWORD, c.POINTER(c.c_size_t),
        ]
        api.InitializeProcThreadAttributeList.restype = w.BOOL
        api.UpdateProcThreadAttribute.argtypes = [
            pointer, w.DWORD, c.c_size_t, pointer, c.c_size_t, pointer, pointer,
        ]
        api.UpdateProcThreadAttribute.restype = w.BOOL
        api.DeleteProcThreadAttributeList.argtypes = [pointer]
        api.DeleteProcThreadAttributeList.restype = None
        api.CreateProcessW.argtypes = [
            w.LPCWSTR, w.LPWSTR, pointer, pointer, w.BOOL, w.DWORD,
            pointer, w.LPCWSTR, c.POINTER(_StartupInfoEx), c.POINTER(_ProcessInformation),
        ]
        api.CreateProcessW.restype = w.BOOL
        api.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        api.WaitForSingleObject.restype = w.DWORD
        api.GetExitCodeProcess.argtypes = [w.HANDLE, c.POINTER(w.DWORD)]
        api.GetExitCodeProcess.restype = w.BOOL
        api.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
        api.TerminateJobObject.restype = w.BOOL
        return api

    def _forwarded_standard_handles(api: c.WinDLL, resources: ExitStack) -> list[int]:
        current = api.GetCurrentProcess()
        handles = []
        for stream, mode in ((-10, "rb"), (-11, "wb"), (-12, "wb")):
            original = api.GetStdHandle(w.DWORD(stream))
            if original in (None, _INVALID_HANDLE):
                sink = resources.enter_context(open(os.devnull, mode))
                original = msvcrt.get_osfhandle(sink.fileno())
            inheritable = w.HANDLE()
            if not api.DuplicateHandle(
                current, original, current, c.byref(inheritable), 0, True, _DUPLICATE_SAME_ACCESS,
            ):
                raise c.WinError(c.get_last_error())
            handle = inheritable.value
            assert handle is not None
            resources.callback(api.CloseHandle, handle)
            handles.append(handle)
        return handles

    def _start_in_job(
        api: c.WinDLL,
        job: int,
        command: list[str],
        process: _ProcessInformation,
        deadline: float | None,
    ) -> None:
        with ExitStack() as resources:
            stdin, stdout, stderr = _forwarded_standard_handles(api, resources)
            streams = (w.HANDLE * 3)(stdin, stdout, stderr)
            jobs = (w.HANDLE * 1)(job)
            size = c.c_size_t()
            api.InitializeProcThreadAttributeList(None, 2, 0, c.byref(size))
            if c.get_last_error() != _ERROR_INSUFFICIENT_BUFFER or not size.value:
                raise c.WinError(c.get_last_error())
            attributes = c.create_string_buffer(size.value)
            if not api.InitializeProcThreadAttributeList(attributes, 2, 0, c.byref(size)):
                raise c.WinError(c.get_last_error())
            resources.callback(api.DeleteProcThreadAttributeList, attributes)
            for attribute, values in ((_ATTRIBUTE_HANDLE_LIST, streams), (_ATTRIBUTE_JOB_LIST, jobs)):
                if not api.UpdateProcThreadAttribute(
                    attributes, 0, attribute, values, c.sizeof(values), None, None,
                ):
                    raise c.WinError(c.get_last_error())

            startup = _StartupInfoEx()
            startup.StartupInfo.cb = c.sizeof(startup)
            startup.StartupInfo.dwFlags = _STARTF_USESTDHANDLES
            startup.StartupInfo.hStdInput = stdin
            startup.StartupInfo.hStdOutput = stdout
            startup.StartupInfo.hStdError = stderr
            startup.lpAttributeList = c.cast(attributes, c.c_void_p)
            argv = c.create_unicode_buffer(list2cmdline(command))
            _remaining_wall_time(deadline)
            if not api.CreateProcessW(
                command[0], argv, None, None, True, _EXTENDED_STARTUPINFO_PRESENT,
                None, None, c.byref(startup), c.byref(process),
            ):
                raise c.WinError(c.get_last_error())

    def _remaining_wall_time(deadline: float | None) -> float:
        if deadline is None:
            return inf
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ProcessDeadlineExceeded("execution stopped: containment wall deadline exceeded")
        return remaining

    def _observed_exit_status(api: c.WinDLL, child: int, deadline: float | None) -> int:
        status = w.DWORD()
        if not api.GetExitCodeProcess(child, c.byref(status)):
            raise c.WinError(c.get_last_error())
        # A rounded kernel wait or scheduling delay may outlast the allowance.
        _remaining_wall_time(deadline)
        # Python's CLI exit expects a signed C integer. Preserve the DWORD.
        return c.c_int32(status.value).value

    def _wait_for_exit(api: c.WinDLL, child: int, deadline: float | None) -> int:
        while True:
            # Short waits let the Python supervisor service Ctrl+C.
            wait_millis = ceil(min(_remaining_wall_time(deadline), 0.1) * 1000)
            result = api.WaitForSingleObject(child, wait_millis)
            if result == _WAIT_TIMEOUT:
                continue
            if result != _WAIT_OBJECT_0:
                raise c.WinError(c.get_last_error())
            return _observed_exit_status(api, child, deadline)

    def _run_windows_job(
        command: list[str], *, memory_bytes: int | None, deadline: float | None,
    ) -> int:
        api = _process_api()
        job = _create_windows_job(api, memory_bytes=memory_bytes)
        process = _ProcessInformation()
        try:
            _start_in_job(api, job, command, process, deadline)
            return _wait_for_exit(api, process.hProcess, deadline)
        finally:
            with ExitStack() as handles:
                if process.hProcess:
                    handles.callback(api.CloseHandle, process.hProcess)
                if process.hThread:
                    handles.callback(api.CloseHandle, process.hThread)
                if not api.CloseHandle(job):
                    error = c.WinError(c.get_last_error())
                    api.TerminateJobObject(job, 1)
                    api.CloseHandle(job)
                    raise error
                if process.hProcess and api.WaitForSingleObject(process.hProcess, _INFINITE) != _WAIT_OBJECT_0:
                    raise c.WinError(c.get_last_error())
