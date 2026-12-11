"""Bounded input adapters used by governed execution hosts."""

from __future__ import annotations

import os
import re
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO

from utf.thirsty_lang.execution import checkpoint_execution, read_file_payload
from utf.thirsty_lang.source_limits import SourceImportBudget

INPUT_LIMIT = 1_048_576
DIRECTORY_ENTRY_LIMIT = 4096
FILE_CHUNKS_MODULE = "thirst::file_chunks"
FILE_LINES_MODULE = "thirst::file_lines"
READ_FILE_CHUNK = "read-file-chunk"
READ_FILE_LINE_CHUNK = "read-file-line-chunk"
CHECK_FILE_LINES = "check-file-lines"
FILE_CHUNK_MAX_OFFSET = (1 << 63) - 1
FILE_CHUNK_BYTES_PER_STEP = 256
READ_TARGETS = {
    "read-file": ("thirst::fs", "thirst::fs.read_file:"),
    "read-bytes": ("thirst::fs", "thirst::fs.read_bytes:"),
    READ_FILE_CHUNK: (FILE_CHUNKS_MODULE, f"{FILE_CHUNKS_MODULE}.read:"),
    READ_FILE_LINE_CHUNK: (FILE_LINES_MODULE, f"{FILE_LINES_MODULE}.read:"),
    CHECK_FILE_LINES: (FILE_LINES_MODULE, f"{FILE_LINES_MODULE}.read:"),
    "file-exists": ("thirst::fs", "thirst::fs.exists:"),
    "list-directory": ("thirst::fs", "thirst::fs.list_dir:"),
    "read-env": ("thirst::env", "thirst::env.get:"),
}
_DEVICE = re.compile(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$", re.I)


def file_parts(path: object) -> tuple[str, ...]:
    if type(path) is not str or len(path.encode("utf-8")) > 4096:
        raise ValueError("Expected a relative file path")
    parts = tuple(path.split("/"))
    if len(parts) > 64 or any(
        not part
        or part in (".", "..")
        or part.endswith((".", " "))
        or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
        or _DEVICE.fullmatch(part.split(".", 1)[0])
        for part in parts
    ):
        raise ValueError("Expected a portable relative file path")
    return parts


def environment_key(key: object) -> str:
    if (
        type(key) is not str
        or not re.fullmatch("[A-Za-z_][A-Za-z_0-9]{0,255}", key)
        or key.upper().startswith("THIRSTY_JS_")
    ):
        raise ValueError("Expected a portable environment key")
    return key


def text_input(value: object) -> str:
    if type(value) is not str or len(value.encode("utf-8")) > INPUT_LIMIT:
        raise ValueError("Expected UTF-8 text of at most 1 MiB")
    return value


def bytes_input(value: object) -> bytes:
    if type(value) is not bytes or len(value) > INPUT_LIMIT:
        raise ValueError("Expected Bytes of at most 1 MiB")
    return value


def decode_file_hex(value: object) -> bytes:
    """Decode the strict, bounded representation used on the Node broker pipe."""
    if (
        type(value) is not str
        or len(value) > 2 * INPUT_LIMIT
        or len(value) % 2
        or re.fullmatch(r"[0-9a-f]*", value) is None
    ):
        raise ValueError("Invalid binary file data")
    return bytes.fromhex(value)


def read_limit(value: object) -> int:
    if type(value) is not int or not 0 <= value <= INPUT_LIMIT:
        raise ValueError("File read limit must be an integer from 0 to 1048576")
    return value


def file_chunk_offset(value: object) -> int:
    if type(value) is not int or not 0 <= value <= FILE_CHUNK_MAX_OFFSET:
        raise ValueError(
            f"File chunk offset must be an Int from 0 to {FILE_CHUNK_MAX_OFFSET}"
        )
    return value


def decode_file_chunk_offset(value: object) -> int:
    if type(value) is not str or re.fullmatch(r"0|[1-9][0-9]{0,18}", value) is None:
        raise ValueError("Invalid portable file chunk offset")
    return file_chunk_offset(int(value))


def file_chunk_limit(value: object) -> int:
    if type(value) is not int or not 1 <= value <= INPUT_LIMIT:
        raise ValueError(f"File chunk limit must be an Int from 1 to {INPUT_LIMIT}")
    return value


def file_path_string(path: object) -> str:
    if type(path) is not str or not path or "\x00" in path:
        raise TypeError("Filesystem operation requires a nonempty path string")
    return path


if sys.platform == "linux":

    @contextmanager
    def _open_linux_directory(parts: tuple[str, ...], root: str) -> Iterator[int]:
        flags = os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY
        with ExitStack() as stack:
            parent = os.open(root, flags)
            stack.callback(os.close, parent)
            for part in parts:
                parent = os.open(part, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
                stack.callback(os.close, parent)
                mode = os.fstat(parent).st_mode
                if stat.S_ISLNK(mode):
                    raise ValueError("Input path contains a link")
                if not stat.S_ISDIR(mode):
                    raise NotADirectoryError("Input path component is not a directory")
            yield parent

    @contextmanager
    def _open_linux_entry(parts: tuple[str, ...], root: str) -> Iterator[int]:
        with _open_linux_directory(parts[:-1], root) as parent, ExitStack() as stack:
            if not parts:
                yield parent
                return
            leaf = os.open(parts[-1], os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, leaf)
            yield leaf

    @contextmanager
    def _open_linux(parts: tuple[str, ...], root: str) -> Iterator[int]:
        # Check the leaf without opening a device, pipe, or symlink target.
        with _open_linux_entry(parts, root) as leaf, ExitStack() as stack:
            expected = os.fstat(leaf)
            if not stat.S_ISREG(expected.st_mode):
                raise ValueError("Input must be a regular file")
            readable = os.open(f"/proc/self/fd/{leaf}", os.O_RDONLY | os.O_NONBLOCK)
            stack.callback(os.close, readable)
            if not os.path.samestat(expected, os.fstat(readable)):
                raise ValueError("Input file identity changed")
            yield readable


if sys.platform == "win32":

    @contextmanager
    def _open_windows(
        parts: tuple[str, ...],
        root: str,
        *,
        directory: bool | None = False,
        write: bool = False,
        delete: bool = False,
    ) -> Iterator[int]:
        """Hold a file descriptor or a native directory/metadata handle.

        Directory None returns a native handle. Delete mode opens the leaf
        with delete access and pins its parents. Write mode opens or creates
        the regular leaf without truncating it.
        """
        import ctypes as c
        import msvcrt
        from ctypes import wintypes as w

        # Open one component relative to an already held directory. Open any
        # reparse point itself, inspect its handle, and reject it before use.
        # Pinning needs directory-list access as well as omitting
        # FILE_SHARE_DELETE. Attribute-only handles do not prevent renames.
        class UnicodeString(c.Structure):
            _fields_ = [
                ("length", w.USHORT),
                ("capacity", w.USHORT),
                ("buffer", c.c_void_p),
            ]

        class ObjectAttributes(c.Structure):
            _fields_ = [
                ("size", w.ULONG),
                ("root", w.HANDLE),
                ("name", c.POINTER(UnicodeString)),
                ("flags", w.ULONG),
                ("security", c.c_void_p),
                ("quality", c.c_void_p),
            ]

        class IoStatusBlock(c.Structure):
            _fields_ = [("status_or_pointer", c.c_void_p), ("information", c.c_size_t)]

        class AttributeTag(c.Structure):
            _fields_ = [("attributes", w.DWORD), ("tag", w.DWORD)]

        kernel = c.WinDLL("kernel32", use_last_error=True)
        ntdll = c.WinDLL("ntdll")
        create = kernel.CreateFileW
        create.argtypes = [
            w.LPCWSTR,
            w.DWORD,
            w.DWORD,
            c.c_void_p,
            w.DWORD,
            w.DWORD,
            w.HANDLE,
        ]
        create.restype = w.HANDLE
        close = kernel.CloseHandle
        close.argtypes = [w.HANDLE]
        close.restype = w.BOOL
        attributes = kernel.GetFileInformationByHandleEx
        attributes.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
        attributes.restype = w.BOOL
        file_type = kernel.GetFileType
        file_type.argtypes = [w.HANDLE]
        file_type.restype = w.DWORD
        open_relative = ntdll.NtCreateFile
        open_relative.argtypes = [
            c.POINTER(w.HANDLE),
            w.ULONG,
            c.POINTER(ObjectAttributes),
            c.POINTER(IoStatusBlock),
            c.c_void_p,
            w.ULONG,
            w.ULONG,
            w.ULONG,
            w.ULONG,
            c.c_void_p,
            w.ULONG,
        ]
        open_relative.restype = w.LONG
        status_to_error = ntdll.RtlNtStatusToDosError
        status_to_error.argtypes = [w.LONG]
        status_to_error.restype = w.ULONG

        read_attributes = 0x0080
        read_data_or_list = 0x0001
        write_data = 0x0002
        delete_access = 0x00010000
        list_directories = (
            read_data_or_list if directory is True or write or delete else 0
        )
        synchronize = 0x00100000
        share_read_write = 0x0003
        open_reparse = 0x00200000
        synchronous = 0x0020
        non_directory = 0x0040

        def check(handle: int, directory: bool | None) -> None:
            info = AttributeTag()
            if not attributes(
                handle, 9, c.byref(info), c.sizeof(info)
            ):  # FileAttributeTagInfo
                raise c.WinError(c.get_last_error())
            if info.attributes & 0x0400:
                raise ValueError("Input path contains a link")
            is_directory = bool(info.attributes & 0x0010)
            if directory is True and not is_directory:
                raise NotADirectoryError("Input path component is not a directory")
            if directory is False and is_directory:
                raise ValueError("Input must be a regular file")
            if file_type(handle) != 1:  # FILE_TYPE_DISK
                raise ValueError("Input must reside on a file system")

        with ExitStack() as directories:
            root_handle = create(
                os.path.abspath(root),
                read_attributes | synchronize | list_directories,
                share_read_write,
                None,
                3,
                0x02000000 | open_reparse,
                None,  # OPEN_EXISTING, BACKUP_SEMANTICS
            )
            if not root_handle or root_handle == c.c_void_p(-1).value:
                raise c.WinError(c.get_last_error())
            directories.callback(close, root_handle)
            check(root_handle, directory=True)
            parent = root_handle
            for index, part in enumerate(parts):
                leaf = index == len(parts) - 1
                expected_kind = directory if leaf else True
                writing = leaf and write
                if writing and _windows_handle_path(parent) != str(
                    Path(root).joinpath(*parts[:-1])
                ):
                    raise ValueError("Output must use the exact directory names")
                encoded = part.encode("utf-16-le")
                buffer = c.create_string_buffer(encoded + b"\x00\x00")
                name = UnicodeString(
                    len(encoded), len(encoded) + 2, c.addressof(buffer)
                )
                obj = ObjectAttributes(
                    c.sizeof(ObjectAttributes), parent, c.pointer(name), 0x40
                )
                result = w.HANDLE()
                status = IoStatusBlock()
                data_access = list_directories
                if leaf and delete:
                    data_access = delete_access
                elif expected_kind is False:
                    data_access = write_data if writing else read_data_or_list
                code = open_relative(
                    c.byref(result),
                    read_attributes | synchronize | data_access,
                    c.byref(obj),
                    c.byref(status),
                    None,
                    0,
                    share_read_write,
                    3 if writing else 1,  # FILE_OPEN_IF / FILE_OPEN
                    open_reparse | synchronous | (non_directory if writing else 0),
                    None,
                    0,
                )
                if code != 0 or result.value is None:
                    raise c.WinError(status_to_error(code))
                handle = result.value
                if expected_kind is not False:
                    directories.callback(close, handle)
                    check(handle, directory=expected_kind)
                    parent = handle
                else:
                    try:
                        check(handle, directory=False)
                        access = os.O_WRONLY if writing else os.O_RDONLY
                        fd = msvcrt.open_osfhandle(
                            handle, access | os.O_BINARY | os.O_NOINHERIT
                        )
                    except BaseException:
                        close(handle)
                        raise
                    directories.callback(os.close, fd)
                    yield fd
            if directory is not False:
                yield parent

    def _windows_handle_path(handle: int) -> str:
        import ctypes as c
        from ctypes import wintypes as w

        get_path = c.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
        get_path.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]
        get_path.restype = w.DWORD
        buffer = c.create_unicode_buffer(32768)
        count = get_path(handle, buffer, len(buffer), 0)
        if not count or count >= len(buffer):
            raise ValueError("Cannot identify the held file path")
        opened = buffer.value
        if opened.startswith("\\\\?\\UNC\\"):
            return "\\\\" + opened[8:]
        if opened.startswith("\\\\?\\"):
            return opened[4:]
        return opened


def _check_input_spelling(fd: int, expected: Path) -> None:
    """Use the same path for the policy target and the file actually opened."""
    if sys.platform == "linux":
        opened = os.readlink(f"/proc/self/fd/{fd}")
    else:
        import msvcrt

        opened = _windows_handle_path(msvcrt.get_osfhandle(fd))
    if opened != str(expected):
        raise ValueError("Input must use the exact file and directory names")


@contextmanager
def _open_input_file(
    parts: tuple[str, ...], *, root: Path | None = None, buffering: int = -1
) -> Iterator[BinaryIO]:
    if sys.platform == "linux":
        open_file = _open_linux
    elif sys.platform == "win32":
        open_file = _open_windows
    else:
        raise ValueError("Held file input is unavailable on this host")
    with open_file(parts, str(root) if root is not None else ".") as fd:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Input must be a regular file")
        if root is not None:
            _check_input_spelling(fd, root.joinpath(*parts))
        with os.fdopen(fd, "rb", buffering=buffering, closefd=False) as stream:
            yield stream


def _canonical_parts(path: str) -> tuple[Path, tuple[str, ...]]:
    candidate = Path(path)
    if not candidate.is_absolute() or str(candidate) != path or ".." in candidate.parts:
        raise ValueError("Expected a canonical absolute path")
    parts = candidate.parts[1:]
    if sys.platform == "win32" and parts:
        parts = file_parts("/".join(parts))
    return candidate, parts


def open_canonical_input(path: str, *, buffering: int = -1) -> AbstractContextManager[BinaryIO]:
    """Open the selected name with no-follow traversal from the filesystem anchor."""
    candidate, parts = _canonical_parts(path)
    if not parts:
        raise ValueError("Expected a canonical absolute file path")
    return _open_input_file(parts, root=Path(candidate.anchor), buffering=buffering)


def canonical_exists(path: str) -> bool:
    """Test existence without following a link introduced after authorization."""
    candidate, parts = _canonical_parts(path)
    try:
        if sys.platform == "linux":
            with _open_linux_entry(parts, candidate.anchor) as fd:
                if stat.S_ISLNK(os.fstat(fd).st_mode):
                    raise ValueError("Input path contains a link")
                _check_input_spelling(fd, candidate)
        elif sys.platform == "win32":
            with _open_windows(parts, candidate.anchor, directory=None) as handle:
                if _windows_handle_path(handle) != path:
                    raise ValueError(
                        "Input must use the exact file and directory names"
                    )
        else:
            raise ValueError("Held filesystem metadata is unavailable on this host")
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return False
    return True


def _directory_names(directory: int | str, *, bounded: bool) -> list[str]:
    if not bounded:
        return os.listdir(directory)
    names: list[str] = []
    size = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            size += len(entry.name.encode("utf-8"))
            if len(names) >= DIRECTORY_ENTRY_LIMIT or size > INPUT_LIMIT:
                raise ValueError("Directory listing exceeds the Node input limit")
            names.append(entry.name)
    return names


def list_canonical_directory(path: str, *, bounded: bool = False) -> list[str]:
    """List a directory while the authorized name is bound to a held directory."""
    candidate, parts = _canonical_parts(path)
    if sys.platform == "linux":
        with _open_linux_directory(parts, candidate.anchor) as directory:
            fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY, dir_fd=directory)
            try:
                _check_input_spelling(fd, candidate)
                return _directory_names(fd, bounded=bounded)
            finally:
                os.close(fd)
    if sys.platform == "win32":
        with _open_windows(parts, candidate.anchor, directory=True) as handle:
            if _windows_handle_path(handle) != path:
                raise ValueError("Input must use the exact directory names")
            # The directory and all its ancestors are pinned while listing.
            return _directory_names(path, bounded=bounded)
    raise ValueError("Held filesystem metadata is unavailable on this host")


def read_file_up_to(stream: BinaryIO, size: int) -> bytes:
    """Read through short reads without over-allocating or reading ahead."""
    data = bytearray()
    while len(data) < size:
        checkpoint_execution()
        segment = stream.read(min(size - len(data), 65_536))
        if not segment:
            break
        data.extend(segment)
    return bytes(data)


FilePayloadReader = Callable[[Callable[[int], bytes], int], bytes]


def read_file_bytes(
    parts: tuple[str, ...],
    limit: int,
    *,
    root: Path | None = None,
    source_budget: SourceImportBudget | None = None,
    payload_reader: FilePayloadReader | None = None,
) -> bytes:
    def read(size: int) -> bytes:
        if payload_reader is not None:
            with _open_input_file(parts, root=root, buffering=0) as stream:
                return read_file_up_to(stream, size)
        with _open_input_file(parts, root=root) as stream:
            if source_budget is not None:
                return source_budget.read(stream, limit)
            return stream.read(size)

    data = read(limit + 1) if payload_reader is None else payload_reader(read, limit + 1)
    if len(data) > limit:
        raise ValueError("File input exceeds max_bytes")
    return data


def read_file_chunk(
    parts: tuple[str, ...],
    offset: int,
    limit: int,
    *,
    root: Path,
    payload_reader: FilePayloadReader | None = None,
) -> bytes:
    """Read at most limit bytes from the authorized, held regular file."""
    def read(size: int) -> bytes:
        with _open_input_file(parts, root=root) as stream:
            fd = stream.fileno()
            available = os.fstat(fd).st_size - offset
            if available <= 0:
                return b""
            os.lseek(fd, offset, os.SEEK_SET)
            # Use the held descriptor directly so a small window cannot read ahead.
            return os.read(fd, min(size, available))

    return read(limit) if payload_reader is None else payload_reader(read, limit)


def read_chunk(
    path: str,
    offset: int,
    max_bytes: int,
    *,
    authorize_path: Callable[[str], None] | None = None,
) -> bytes:
    """Read a single byte window without retaining state between calls."""
    parts = file_parts(path)
    offset = file_chunk_offset(offset)
    limit = file_chunk_limit(max_bytes)
    return governed_file_chunk(
        parts, offset, limit, root=Path.cwd(), authorize_path=authorize_path
    )


def governed_file_chunk(
    parts: tuple[str, ...],
    offset: int,
    limit: int,
    *,
    root: Path,
    authorize_path: Callable[[str], None] | None = None,
) -> bytes:
    """Read an authorized window under a fixed root using the active budgets."""
    if authorize_path is not None:
        authorize_path(str(root.joinpath(*parts)))
    checkpoint_execution()
    data = read_file_chunk(parts, offset, limit, root=root, payload_reader=read_file_payload)
    for _ in range(0, len(data), FILE_CHUNK_BYTES_PER_STEP):
        checkpoint_execution(step=True)
    checkpoint_execution()
    return data


def read_file(parts: tuple[str, ...], limit: int, *, root: Path | None = None) -> str:
    return read_file_bytes(parts, limit, root=root).decode("utf-8")


def read_bytes(
    path: str,
    max_bytes: int = INPUT_LIMIT,
    *,
    authorize_path: Callable[[str], None] | None = None,
) -> bytes:
    """Read the bounded file using the same fixed name checked by the caller."""
    parts = file_parts(path)
    limit = read_limit(max_bytes)
    root = Path.cwd()
    if authorize_path is not None:
        authorize_path(str(root.joinpath(*parts)))
    return read_file_bytes(parts, limit, root=root, payload_reader=read_file_payload)
