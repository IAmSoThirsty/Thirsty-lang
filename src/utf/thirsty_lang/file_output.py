"""Bounded atomic file publication under the host's working directory."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import (
    AbstractContextManager,
    ExitStack,
    contextmanager,
    nullcontext,
    suppress,
)
from pathlib import Path
from uuid import uuid4

from utf.thirsty_lang import js_input

WRITE_MODULE = "thirst::fs"
WRITE_FUNCTION = "write_file_atomic"
WRITE_TARGET_PREFIX = f"{WRITE_MODULE}.{WRITE_FUNCTION}:"
WRITE_BYTES_TARGET_PREFIX = f"{WRITE_MODULE}.write_bytes_atomic:"
MKDIR_TARGET_PREFIX = f"{WRITE_MODULE}.mkdir:"
REMOVE_TARGET_PREFIX = f"{WRITE_MODULE}.remove:"
_STAGE_PREFIX = ".thirsty-stage-"
PublicationBoundary = Callable[
    [str], AbstractContextManager[Callable[[Callable[[], None]], None]]
]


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
        raise ValueError("Held directory access is unavailable on this host")


def missing_directories(path: str) -> tuple[Path, ...]:
    """Plan the exact names a recursive mkdir would have to create."""
    expected, parts = js_input._canonical_parts(path)
    root = Path(expected.anchor)
    try:
        with _parent(root, parts):
            return ()
    except FileNotFoundError:
        pass

    existing, missing = 0, len(parts)
    while missing - existing > 1:
        middle = (existing + missing) // 2
        try:
            with _parent(root, parts[:middle]):
                existing = middle
        except FileNotFoundError:
            missing = middle
    return tuple(
        root.joinpath(*parts[:depth]) for depth in range(missing, len(parts) + 1)
    )


def create_canonical_directories(
    path: str, missing: tuple[Path, ...], checkpoint: Callable[[], None]
) -> bool:
    """Create only the admitted names through verified parent directories."""
    expected, parts = js_input._canonical_parts(path)
    root = Path(expected.anchor)
    for candidate in missing:
        with _parent(root, candidate.parts[1:-1]) as (directory, fd):
            if fd is not None:
                js_input._check_input_spelling(fd, candidate.parent)
            checkpoint()
            try:
                os.mkdir(directory / candidate.name, dir_fd=fd)
            except FileExistsError:
                # Confirm the winner through a held no-follow open below.
                pass
    with _parent(root, parts):
        return True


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


if sys.platform == "linux":

    def _remove_linux_entry(
        parts: tuple[str, ...],
        expected: Path,
        checkpoint: Callable[[], None],
        directory_only: bool,
    ) -> bool:
        name = parts[-1]
        with (
            js_input._open_linux_directory(parts[:-1], expected.anchor) as parent,
            ExitStack() as handles,
        ):
            leaf = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
            handles.callback(os.close, leaf)
            identity = os.fstat(leaf)
            if stat.S_ISLNK(identity.st_mode):
                raise ValueError("Removal path contains a link")
            if stat.S_ISDIR(identity.st_mode):
                remove = os.rmdir
            elif stat.S_ISREG(identity.st_mode) and not directory_only:
                remove = os.unlink
            else:
                return False
            js_input._check_input_spelling(parent, expected.parent)
            js_input._check_input_spelling(leaf, expected)
            observed = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not os.path.samestat(identity, observed):
                raise ValueError("Removal entry changed before dispatch")
            checkpoint()
            remove(name, dir_fd=parent)
        return True

    @contextmanager
    def _open_linux_output(parts: tuple[str, ...], expected: Path) -> Iterator[int]:
        with (
            js_input._open_linux_directory(parts[:-1], expected.anchor) as parent,
            ExitStack() as handles,
        ):
            js_input._check_input_spelling(parent, expected.parent)
            try:
                leaf = os.open(parts[-1], os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
            except FileNotFoundError:
                fd = os.open(
                    parts[-1],
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o666,
                    dir_fd=parent,
                )
                handles.callback(os.close, fd)
            else:
                handles.callback(os.close, leaf)
                identity = os.fstat(leaf)
                if not stat.S_ISREG(identity.st_mode):
                    raise ValueError("File output must name a regular file")
                fd = os.open(f"/proc/self/fd/{leaf}", os.O_WRONLY | os.O_NONBLOCK)
                handles.callback(os.close, fd)
                if not os.path.samestat(identity, os.fstat(fd)):
                    raise ValueError("Output file identity changed")
            yield fd


if sys.platform == "win32":

    def _remove_windows_entry(
        parts: tuple[str, ...],
        expected: Path,
        checkpoint: Callable[[], None],
        directory_only: bool,
    ) -> bool:
        import ctypes as c
        from ctypes import wintypes as w

        set_info = c.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
        set_info.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
        set_info.restype = w.BOOL
        file_disposition_info = 4
        delete_file = c.c_ubyte(1)  # FILE_DISPOSITION_INFO.DeleteFile (BOOLEAN)
        with js_input._open_windows(
            parts,
            expected.anchor,
            directory=True if directory_only else None,
            delete=True,
        ) as handle:
            if js_input._windows_handle_path(handle) != str(expected):
                raise ValueError("Removal must use the exact file and directory names")
            checkpoint()
            if not set_info(
                handle,
                file_disposition_info,
                c.byref(delete_file),
                c.sizeof(delete_file),
            ):
                raise c.WinError(c.get_last_error())
        return True


def remove_canonical_entry(
    path: str, checkpoint: Callable[[], None], *, directory_only: bool = False
) -> bool:
    """Remove one admitted file or empty directory without following a link."""
    expected, parts = js_input._canonical_parts(path)
    if not parts:
        raise ValueError("Removal requires a name within the filesystem")
    try:
        if sys.platform == "linux":
            return _remove_linux_entry(parts, expected, checkpoint, directory_only)
        if sys.platform == "win32":
            return _remove_windows_entry(parts, expected, checkpoint, directory_only)
    except (FileNotFoundError, NotADirectoryError):
        return False
    raise ValueError("Held entry removal is unavailable on this host")


def write_canonical_file(
    path: str, data: str, *, before_write: Callable[[], None] | None = None
) -> int:
    """Write to the authorized regular file in place using host text encoding."""
    if not isinstance(data, str):
        raise TypeError("File output requires text")
    expected, parts = js_input._canonical_parts(path)
    if not parts:
        raise ValueError("File output must name a regular file")
    if sys.platform == "win32":
        output = js_input._open_windows(parts, expected.anchor, write=True)
    elif sys.platform == "linux":
        output = _open_linux_output(parts, expected)
    else:
        raise ValueError("Held file output is unavailable on this host")
    with output as fd:
        js_input._check_input_spelling(fd, expected)
        with os.fdopen(fd, "w", closefd=False) as stream:
            if before_write is not None:
                before_write()
            stream.truncate(0)
            return stream.write(data)


def write_file_atomic(
    path: str,
    data: str,
    *,
    before_publish: Callable[[], None] | None = None,
    authorize_path: Callable[[str], None] | None = None,
    publication: PublicationBoundary | None = None,
    reserve_bytes: Callable[[int], None] | None = None,
) -> int:
    """Publish staged UTF-8 and report its character count."""
    return _write_atomic(
        path,
        data,
        binary=False,
        root=None,
        before_publish=before_publish,
        authorize_path=authorize_path,
        publication=publication,
        reserve_bytes=reserve_bytes,
    )


def write_bytes_atomic(
    path: str,
    data: bytes,
    *,
    root: Path | None = None,
    replace_existing: bool = True,
    before_publish: Callable[[], None] | None = None,
    authorize_path: Callable[[str], None] | None = None,
    publication: PublicationBoundary | None = None,
    reserve_bytes: Callable[[int], None] | None = None,
) -> int:
    """Publish bounded native Bytes with optional create-only semantics."""
    return _write_atomic(
        path,
        data,
        binary=True,
        root=root,
        replace_existing=replace_existing,
        before_publish=before_publish,
        authorize_path=authorize_path,
        publication=publication,
        reserve_bytes=reserve_bytes,
    )


def _write_atomic(
    path: str,
    data: str | bytes,
    *,
    binary: bool,
    root: Path | None,
    before_publish: Callable[[], None] | None,
    authorize_path: Callable[[str], None] | None,
    publication: PublicationBoundary | None,
    reserve_bytes: Callable[[int], None] | None,
    replace_existing: bool = True,
) -> int:
    parts = output_parts(path)
    root = Path.cwd() if root is None else root
    expected = root.joinpath(*parts)
    if authorize_path is not None:
        authorize_path(str(expected))
    if binary:
        payload = js_input.bytes_input(data)
        count = len(payload)
    else:
        text = js_input.text_input(data)
        payload = text.encode("utf-8")
        count = len(text)
    if reserve_bytes is not None:
        reserve_bytes(len(payload))
    with _parent(root, parts[:-1]) as (directory, dir_fd):
        target = directory / parts[-1]
        exists = _existing_file(target, expected, dir_fd)
        if exists and not replace_existing:
            raise FileExistsError(f"File already exists: {expected}")
        staged = directory / f"{_STAGE_PREFIX}{uuid4().hex}"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(staged, flags, 0o600, dir_fd=dir_fd)
        try:
            with os.fdopen(fd, "wb") as stream:
                if stream.write(payload) != len(payload):
                    raise OSError("Incomplete staged file write")
                stream.flush()
                os.fsync(stream.fileno())
            if before_publish is not None:
                before_publish()
            if publication is None and authorize_path is not None:
                authorize_path(str(expected))

            def publish_name() -> None:
                if exists:
                    os.replace(staged, target, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                elif dir_fd is not None:
                    # Publish a new name without overwriting a concurrent creator.
                    os.link(staged, target, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                else:
                    os.rename(staged, target)

            with (
                publication(str(expected)) if publication is not None else nullcontext()
            ) as publish:
                if dir_fd is not None and os.readlink(f"/proc/self/fd/{dir_fd}") != str(
                    expected.parent
                ):
                    raise ValueError("Output directory moved before publication")
                if exists and not _existing_file(target, expected, dir_fd):
                    raise FileNotFoundError("Output disappeared before publication")
                if publish is None:
                    publish_name()
                else:
                    publish(publish_name)
        finally:
            # Preserve terminal policy/stop failures, even if the OS refuses
            # cleanup. The private temporary name is never the published name.
            with suppress(OSError):
                os.unlink(staged, dir_fd=dir_fd)
    return count
