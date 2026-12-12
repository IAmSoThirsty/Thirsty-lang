"""OS ownership helpers for subprocesses launched by the language hosts."""

import os
import signal
import sys
from collections.abc import Callable
from contextlib import closing, suppress

WINDOWS_CREATE_SUSPENDED = 0x00000004


def posix_child_exited(pid: int) -> bool:
    """Observe completion while retaining the leader's process-group ID."""
    if sys.platform == "win32":
        raise OSError("POSIX process groups are unavailable on Windows")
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
                return bool(queue.control([watch], 1, 0))
            except ProcessLookupError:
                # An exit can precede registration. The launcher owns reaping.
                return True
    return bool(os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT))


def terminate_posix_group(pid: int) -> None:
    """Signal only the group of a child that the launcher still owns."""
    if sys.platform == "win32":
        raise OSError("POSIX process groups are unavailable on Windows")
    if sys.platform != "darwin":
        # waitid raises ChildProcessError if another waiter reaped the leader.
        posix_child_exited(pid)
    with suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)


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

    _JOB_EXTENDED_LIMIT_INFORMATION = 9
    _JOB_LIMIT_COMMITTED_MEMORY = 0x00000200
    _JOB_LIMIT_KILL_ON_CLOSE = 0x00002000

    def _create_windows_job(api: c.WinDLL, *, memory_bytes: int | None = None) -> int:
        if memory_bytes is not None and (
            type(memory_bytes) is not int or not 0 < memory_bytes <= c.c_size_t(-1).value
        ):
            raise ValueError("Windows job memory limit must fit SIZE_T")
        api.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
        api.CreateJobObjectW.restype = w.HANDLE
        api.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
        api.SetInformationJobObject.restype = w.BOOL
        api.CloseHandle.argtypes = [w.HANDLE]
        api.CloseHandle.restype = w.BOOL

        job = api.CreateJobObjectW(None, None)
        if not job:
            raise c.WinError(c.get_last_error())
        try:
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = _JOB_LIMIT_KILL_ON_CLOSE
            if memory_bytes is not None:
                limits.BasicLimitInformation.LimitFlags |= _JOB_LIMIT_COMMITTED_MEMORY
                limits.JobMemoryLimit = memory_bytes
            if not api.SetInformationJobObject(
                job, _JOB_EXTENDED_LIMIT_INFORMATION, c.byref(limits), c.sizeof(limits)
            ):
                raise c.WinError(c.get_last_error())
        except BaseException:
            api.CloseHandle(job)
            raise
        return int(job)

    def assign_windows_job(pid: int) -> Callable[[], None]:
        api = c.WinDLL("kernel32", use_last_error=True)
        api.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        api.OpenProcess.restype = w.HANDLE
        api.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        api.AssignProcessToJobObject.restype = w.BOOL
        job = _create_windows_job(api)
        try:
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

    class _ThreadEntry(c.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("usage", w.DWORD),
            ("thread_id", w.DWORD),
            ("owner_pid", w.DWORD),
            ("base_priority", w.LONG),
            ("delta_priority", w.LONG),
            ("flags", w.DWORD),
        ]

    def resume_windows_child(pid: int, before_resume: Callable[[], object]) -> None:
        """Resume the initial thread of an assigned, suspended process."""
        api = c.WinDLL("kernel32", use_last_error=True)
        api.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
        api.CreateToolhelp32Snapshot.restype = w.HANDLE
        api.Thread32First.argtypes = [w.HANDLE, c.POINTER(_ThreadEntry)]
        api.Thread32First.restype = w.BOOL
        api.Thread32Next.argtypes = api.Thread32First.argtypes
        api.Thread32Next.restype = w.BOOL
        api.OpenThread.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        api.OpenThread.restype = w.HANDLE
        api.GetProcessIdOfThread.argtypes = [w.HANDLE]
        api.GetProcessIdOfThread.restype = w.DWORD
        api.ResumeThread.argtypes = [w.HANDLE]
        api.ResumeThread.restype = w.DWORD
        api.CloseHandle.argtypes = [w.HANDLE]
        api.CloseHandle.restype = w.BOOL

        snapshot = api.CreateToolhelp32Snapshot(0x00000004, 0)  # TH32CS_SNAPTHREAD
        if snapshot == c.c_void_p(-1).value:
            raise c.WinError(c.get_last_error())
        try:
            entry = _ThreadEntry()
            size = c.sizeof(entry)
            entry.size = size
            present = api.Thread32First(snapshot, c.byref(entry))
            thread_ids = []
            owner_field_end = _ThreadEntry.owner_pid.offset + c.sizeof(w.DWORD)
            while present:
                if entry.size >= owner_field_end and entry.owner_pid == pid:
                    thread_ids.append(entry.thread_id)
                entry.size = size
                present = api.Thread32Next(snapshot, c.byref(entry))
            error = c.get_last_error()
            if error != 18:  # ERROR_NO_MORE_FILES
                raise c.WinError(error)
        finally:
            api.CloseHandle(snapshot)

        if len(thread_ids) != 1:
            raise OSError("Expected exactly one thread in the suspended child")
        thread = api.OpenThread(0x0002 | 0x0800, False, thread_ids[0])
        if not thread:
            raise c.WinError(c.get_last_error())
        try:
            owner = api.GetProcessIdOfThread(thread)
            if not owner:
                raise c.WinError(c.get_last_error())
            if owner != pid:
                raise OSError("The suspended thread no longer belongs to the child")
            before_resume()
            suspend_count = api.ResumeThread(thread)
            if suspend_count == 0xFFFFFFFF:
                raise c.WinError(c.get_last_error())
            if suspend_count != 1:
                raise OSError("The child did not have the expected suspend count")
        finally:
            api.CloseHandle(thread)
