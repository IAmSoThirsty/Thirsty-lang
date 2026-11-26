"""Behavior of the file descriptor used by governed Node reads."""

import os
import subprocess
import sys

import pytest

from utf.thirsty_lang.js_input import file_parts, read_file


@pytest.mark.parametrize(
    "name",
    [
        "../input",
        "/root",
        "a//file",
        "a/./file",
        "a/../file",
        "C:/input",
        "a\\file",
        "folder/NUL.txt",
        "dir/file:stream",
        "name.",
        "name ",
        "x\x00",
    ],
)
def test_file_names_are_portable_relative_targets(name):
    with pytest.raises(ValueError):
        file_parts(name)


@pytest.mark.skipif(
    sys.platform not in ("linux", "win32"), reason="Node file input hosts"
)
def test_bounded_regular_utf8_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "dir").mkdir()
    file = tmp_path / "dir" / "sample.txt"
    file.write_bytes(b"caf\xc3\xa9")
    parts = file_parts("dir/sample.txt")
    assert read_file(parts, 5) == "café"
    with pytest.raises(ValueError, match="max_bytes"):
        read_file(parts, 4)
    with pytest.raises((OSError, ValueError)):
        read_file(("dir",), 10)
    file.write_bytes(b"\xff")
    with pytest.raises(UnicodeDecodeError):
        read_file(parts, 10)


@pytest.mark.skipif(
    sys.platform not in ("linux", "win32"), reason="Node file input hosts"
)
def test_directory_links_are_never_traversed(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    target = tmp_path / "fixture"
    target.mkdir()
    (target / "sample.txt").write_text("synthetic input", encoding="utf-8")
    link = root / "link"
    if sys.platform == "win32":
        # A junction tests the Windows reparse path without symlink privileges.
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            check=False,
            timeout=15,
        )
        if result.returncode:
            pytest.fail("Could not create the temporary junction fixture")
    else:
        link.symlink_to(target, target_is_directory=True)
        (root / "leaf.txt").symlink_to(target / "sample.txt")
        os.mkfifo(root / "pipe")
    monkeypatch.chdir(root)
    with pytest.raises((OSError, ValueError)):
        read_file(file_parts("link/sample.txt"), 40)
    if sys.platform == "linux":
        for unsafe in ("leaf.txt", "pipe"):
            with pytest.raises((OSError, ValueError)):
                read_file((unsafe,), 40)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux procfd reopening")
def test_linux_reads_the_held_inode_after_a_name_is_replaced(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "sample.txt"
    path.write_bytes(b"original fixture")
    real_open = os.open

    def replace_before_read(path_to_open, *args, **kwargs):
        if str(path_to_open).startswith("/proc/self/fd/"):
            path.rename(tmp_path / "original.txt")
            path.write_bytes(b"replacement fixture")
        return real_open(path_to_open, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_before_read)
    assert read_file(("sample.txt",), 48) == "original fixture"
    assert path.read_bytes() == b"replacement fixture"
