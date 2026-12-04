"""Bounded atomic UTF-8 publication under the host's working directory."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

from utf.thirsty_lang import js_input

WRITE_MODULE = "thirst::fs"
WRITE_FUNCTION = "write_file_atomic"
WRITE_TARGET_PREFIX = f"{WRITE_MODULE}.{WRITE_FUNCTION}:"
_STAGE_PREFIX = ".thirsty-stage-"


def output_parts(path: object) -> tuple[str, ...]:
    parts = js_input.file_parts(path)
    if any(part.casefold().startswith(_STAGE_PREFIX) for part in parts):
        raise ValueError("Reserved file output name")
    return parts


@contextmanager
def _parent(root: Path, parts: tuple[str, ...]) -> Iterator[tuple[Path, int | None]]:
    expected = root.joinpath(*parts)
    if sys.platform == "win32":
        with js_input._open_windows(parts, str(root), directory=True) as handle:
            if js_input._windows_handle_path(handle) != str(expected):
                raise ValueError("Output must use the exact directory names")
            yield expected, None
    elif sys.platform == "linux":
        with js_input._open_linux_directory(parts, str(root)) as fd:
            if os.readlink(f"/proc/self/fd/{fd}") != str(expected):
                raise ValueError("Output must use the exact directory names")
            yield Path("."), fd
    else:
        raise ValueError("Atomic file output is unavailable on this host")


def _existing_file(target: Path, expected: Path, dir_fd: int | None) -> bool:
    try:
        info = os.lstat(target, dir_fd=dir_fd)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("File output must name a regular file or a new file")
    if sys.platform == "linux":
        fd = os.open(target, os.O_PATH | os.O_NOFOLLOW, dir_fd=dir_fd)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("File output must name a regular file")
            if os.readlink(f"/proc/self/fd/{fd}") != str(expected):
                raise ValueError("Output must use the exact file name")
        finally:
            os.close(fd)
    else:
        # The caller pins the containing directories. Existing names must use
        # their real spelling, including Windows case and long names.
        if str(target.resolve(strict=True)) != str(expected):
            raise ValueError("Output must use the exact file name")
    return True


def write_file_atomic(
    path: str,
    data: str,
    *,
    before_publish: Callable[[], None] | None = None,
    authorize_path: Callable[[str], None] | None = None,
) -> int:
    """Publish UTF-8 and pass a fixed destination to the host's authority checks."""
    parts = output_parts(path)
    root = Path.cwd()
    expected = root.joinpath(*parts)
    if authorize_path is not None:
        authorize_path(str(expected))
    data = js_input.text_input(data)
    payload = data.encode("utf-8")
    with _parent(root, parts[:-1]) as (directory, dir_fd):
        target = directory / parts[-1]
        exists = _existing_file(target, expected, dir_fd)
        staged = directory / f"{_STAGE_PREFIX}{uuid4().hex}"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(staged, flags, 0o600, dir_fd=dir_fd)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if before_publish is not None:
                before_publish()
            if authorize_path is not None:
                authorize_path(str(expected))
            if dir_fd is not None and os.readlink(f"/proc/self/fd/{dir_fd}") != str(
                expected.parent
            ):
                raise ValueError("Output directory moved before publication")
            if exists:
                if not _existing_file(target, expected, dir_fd):
                    raise FileNotFoundError("Output disappeared before publication")
                os.replace(staged, target, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            elif dir_fd is not None:
                # Publish a new name without overwriting a concurrent creator.
                os.link(staged, target, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            else:
                os.rename(staged, target)
        finally:
            # Preserve terminal policy/stop failures, even if the OS refuses
            # cleanup. The private temporary name is never the published name.
            with suppress(OSError):
                os.unlink(staged, dir_fd=dir_fd)
    return len(data)
