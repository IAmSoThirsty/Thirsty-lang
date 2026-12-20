"""Check package identity with conflicting import paths and installation records."""

import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from utf import _version

ROOT = Path(__file__).resolve().parents[1]


def _module(root: Path) -> Path:
    path = root / "utf" / "_version.py"
    path.parent.mkdir(parents=True)
    shutil.copyfile(_version.__file__, path)
    return path


def _metadata(root: Path, version: str, record: str | None, name="thirsty-lang"):
    info = root / f"thirsty_lang-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n\n",
        encoding="utf-8",
    )
    if record is not None:
        (info / "RECORD").write_text(record, encoding="utf-8")


def test_checkout_identity_ignores_other_distributions_and_cwd(tmp_path):
    _metadata(tmp_path, "7.0.0", "utf/_version.py,,\n")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "thirsty-lang"\nversion = "8.0.0"\n', encoding="utf-8"
    )
    expected = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            """
import sys
from importlib.metadata import version
from pathlib import Path
src, expected = sys.argv[1:]
sys.path[:0] = [str(Path.cwd()), src]
assert version("thirsty-lang") == "7.0.0"
from utf.tarl import lsp
import thirsty_lang
import utf.thirsty_lang as tl
from utf.thirsty_lang import cli, chimera
assert Path(tl.__file__).is_relative_to(Path(src))
assert thirsty_lang is tl
assert tl.__version__ == cli.__version__ == lsp.PACKAGE_VERSION == expected
assert chimera._read_public_resource("release") == expected
assert lsp.TarlLanguageServer()._on_initialize({})["serverInfo"]["version"] == expected
html = Path(cli._build_pyodide('pour "ok"', "launcher")).read_text(encoding="utf-8")
assert f'const EXPECTED_VERSION = "{expected}"' in html
""",
            str(ROOT / "src"),
            expected["version"],
        ],
        cwd=tmp_path,
        check=True,
    )


def test_duplicate_version_headers_are_ambiguous(tmp_path):
    module = _module(tmp_path)
    _metadata(tmp_path, "1.0.0", "utf/_version.py,,\n", "thirsty-lang\nVersion: 2.0.0")
    assert _version._resolve_version(module) is None


def test_wheel_requires_unique_owner_and_preserves_local_version(tmp_path):
    module = _module(tmp_path)
    _metadata(tmp_path, "1.0.0", "utf/tarl/lsp.py,,\n")
    _metadata(tmp_path, "2.0.0", None)
    _metadata(tmp_path, "3.0.0", "utf/_version.py\n")
    assert _version._resolve_version(module) is None
    _metadata(tmp_path, "4.0.0+dev.123.gabc", "utf/_version.py,,\n")
    assert _version._resolve_version(module) == "4.0.0+dev.123.gabc"
    _metadata(tmp_path, "5.0.0", "utf/_version.py,,\n")
    assert _version._resolve_version(module) is None


@pytest.mark.parametrize(
    ("name", "version"),
    [("different", "1.2.3"), ("thirsty-lang", "invalid"), ("thirsty-lang", "9.1..2")],
)
def test_wrong_project_and_malformed_wheel_identity(tmp_path, name, version):
    module = _module(tmp_path)
    _metadata(tmp_path, version, "utf/_version.py,,\n", name)
    assert _version._resolve_version(module) is None


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ('name="thirsty_lang"\nversion="2.0rc1+dev.5"', "2.0rc1+dev.5"),
        ('name="other"\nversion="1.2.3"', None),
        ('name="thirsty-lang"\nversion="1.2<script>"', None),
        ('name="thirsty-lang"\nversion=42', None),
        ("broken", None),
    ],
)
def test_editable_project_identity(tmp_path, content, expected):
    module = _module(tmp_path / "src")
    (tmp_path / "pyproject.toml").write_text("[project]\n" + content, encoding="utf-8")
    assert _version._resolve_version(module) == expected
