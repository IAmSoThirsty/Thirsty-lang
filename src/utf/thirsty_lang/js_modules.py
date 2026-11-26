"""Source dependencies compiled into a governed Node artifact."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from utf.thirsty_lang.ast import ImportStmt, Program
from utf.thirsty_lang.js_input import file_parts, read_file
from utf.thirsty_lang.shield_profile import module_shield

_MAX_DEPTH = 12
_MAX_INSTANTIATIONS = 48
_MAX_SOURCE_BYTES = 256 * 1024
_MAX_CLOSURE_BYTES = 4 * 1024 * 1024


@dataclass
class SourceModule:
    parts: tuple[str, ...]
    program: Program
    digest: str
    imports: dict[int, int] = field(default_factory=dict)

    @property
    def path(self) -> str:
        return "/".join(self.parts)


def _dependency_parts(parent: tuple[str, ...], name: str) -> tuple[str, ...]:
    # Permit importer-relative parents at the start only. A symlink in a
    # canceled inner portion would otherwise change reference semantics.
    if len(name.encode("utf-8")) > 4096 or len(name.split("/")) > 64:
        raise ValueError("Local source import path exceeds the portable limit")
    parts = list(parent)
    names = name.split("/")
    while names and names[0] in {".", ".."}:
        if names.pop(0) == "..":
            if not parts:
                raise ValueError("Local source import escapes the entry directory")
            parts.pop()
    return file_parts("/".join((*parts, *names)))


def compile_source_closure(entry: Path, program: Program, check_source):
    """Read dependencies as data, expanding each static import into its own instance.

    Each distinct file is read once. Repeated imports still create fresh bindings
    and fresh nominal types at runtime, as on the reference interpreter.
    """
    entry = entry.resolve()
    directory = entry.parent
    root = SourceModule((entry.name,), program, "")
    modules = [root]
    sources: dict[tuple[str, ...], tuple[Program, str, int]] = {}
    remaining = _MAX_CLOSURE_BYTES

    def visit(owner: SourceModule, stack: tuple[tuple[str, ...], ...]) -> None:
        nonlocal remaining
        for stmt in owner.program.stmts:
            if not isinstance(stmt, ImportStmt) or not stmt.module_path.endswith(
                ".thirsty"
            ):
                continue
            if len(modules) > _MAX_INSTANTIATIONS or len(stack) > _MAX_DEPTH:
                raise ValueError("Local source import graph exceeds its limits")
            parts = _dependency_parts(owner.parts[:-1], stmt.module_path)
            key = tuple(os.path.normcase(part) for part in parts)
            if key in stack:
                raise ValueError(f"Cyclic local source import: {'/'.join(parts)}")
            if parts not in sources:
                try:
                    source = read_file(parts, _MAX_SOURCE_BYTES, root=directory)
                except (OSError, ValueError) as error:
                    raise ValueError(
                        f"Cannot read local source import {'/'.join(parts)!r}: {error}"
                    ) from error
                raw = source.encode("utf-8")
                child, errors, _ = check_source(
                    source.replace("\r\n", "\n").replace("\r", "\n")
                )
                if errors or child.parse_failed:
                    detail = f": {errors[0].message}" if errors else ""
                    raise ValueError(
                        f"Invalid local source import {'/'.join(parts)!r}{detail}"
                    )
                if module_shield(child) is not None:
                    raise ValueError(
                        "A shield source must be launched as an entry module"
                    )
                sources[parts] = (child, hashlib.sha256(raw).hexdigest(), len(raw))
            child, digest, length = sources[parts]
            remaining -= length
            if remaining < 0:
                raise ValueError(
                    "Local source import graph exceeds its source byte limit"
                )
            dependency = SourceModule(parts, child, digest)
            owner.imports[id(stmt)] = len(modules)
            modules.append(dependency)
            visit(dependency, (*stack, key))

    visit(root, ((os.path.normcase(entry.name),),))
    return directory, modules
