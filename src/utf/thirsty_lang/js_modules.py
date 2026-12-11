"""Source dependencies compiled into a governed Node artifact."""

from __future__ import annotations

import hashlib
import os
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from utf.thirsty_lang.ast import ImportStmt, Program
from utf.thirsty_lang.checker import Checker
from utf.thirsty_lang.js_input import file_parts, read_file_bytes
from utf.thirsty_lang.package_catalog import PREFIX, is_source_import
from utf.thirsty_lang.package_manager import content_integrity
from utf.thirsty_lang.shield_profile import module_shield
from utf.thirsty_lang.source_limits import SourceImportBudget, SourceImportLimitError
from utf.thirsty_lang.typesys import ModuleType, Type

if TYPE_CHECKING:
    from utf.thirsty_lang.module_system import LockedImports

_MAX_SOURCE_BYTES = 256 * 1024


@dataclass
class SourceModule:
    parts: tuple[str, ...]
    program: Program
    digest: str
    imports: dict[int, int] = field(default_factory=dict)
    source_integrity: str = ""
    annotation_leaves: dict[tuple[int, str], dict[str, Type]] | None = None
    alias_annotations: dict[tuple[int, str], Type] = field(default_factory=dict)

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


def read_locked_source(path: Path, lock: LockedImports) -> str:
    """Check the exact source consumed, through the project's held directory handles."""
    lock.check_source_route(None, path)
    return _read_locked_source_bytes(path, lock).decode("utf-8")


def _read_locked_source_bytes(
    path: Path, lock: LockedImports, budget: SourceImportBudget | None = None
) -> bytes:
    expected = lock.source_integrity(path)
    relative = path.relative_to(lock.root).as_posix()
    source = read_file_bytes(
        file_parts(relative), _MAX_SOURCE_BYTES, root=lock.root, source_budget=budget
    )
    if content_integrity(source) != expected:
        raise ImportError(f"Lockfile integrity check failed: '{relative}' changed")
    return source


def compile_source_closure(
    entry: Path, program: Program, check_source, *, lock: LockedImports | None = None
):
    """Read dependencies as data, expanding each static import into its own instance.

    Each distinct file is read once. Repeated imports still create fresh bindings
    and fresh nominal types at runtime, as on the reference interpreter.
    """
    if lock is None:
        entry = entry.resolve()
    else:
        lock.source_integrity(entry)
    directory = (
        lock.root if lock is not None and lock.catalog is not None else entry.parent
    )
    entry_parts = entry.relative_to(directory).parts
    if lock is not None:
        lock.check_source_route(None, entry)
    root = SourceModule(entry_parts, program, "")
    modules = [root]
    sources: dict[tuple[str, ...], tuple[Program, str, int, str]] = {}
    budget = SourceImportBudget()

    def visit(owner: SourceModule, stack: tuple[tuple[str, ...], ...]) -> None:
        for stmt in owner.program.stmts:
            if isinstance(stmt, ImportStmt) and is_source_import(stmt.module_path):
                with budget.importing():
                    expand(owner, stmt, stack)

    def expand(
        owner: SourceModule, stmt: ImportStmt, stack: tuple[tuple[str, ...], ...]
    ) -> None:
        requester = directory.joinpath(*owner.parts)
        if stmt.module_path.startswith(PREFIX):
            if stmt.alias is None:
                raise ValueError("Package imports require an explicit alias")
            if lock is None:
                raise ValueError(
                    "Package imports require --locked and a verified registry lock"
                )
            parts = (
                lock.package_source(requester, stmt.module_path)
                .relative_to(directory)
                .parts
            )
        else:
            parts = _dependency_parts(owner.parts[:-1], stmt.module_path)
            if lock is not None:
                lock.check_source_route(requester, directory.joinpath(*parts))
        key = tuple(os.path.normcase(part) for part in parts)
        if key in stack:
            raise ValueError(f"Cyclic local source import: {'/'.join(parts)}")
        if parts in sources:
            child, digest, length, integrity = sources[parts]
            budget.charge(length)
        else:
            try:
                raw = (
                    read_file_bytes(
                        parts, _MAX_SOURCE_BYTES, root=directory, source_budget=budget
                    )
                    if lock is None
                    else _read_locked_source_bytes(
                        directory.joinpath(*parts), lock, budget
                    )
                )
                source = raw.decode("utf-8")
            except SourceImportLimitError:
                raise
            except (OSError, ValueError) as error:
                raise ValueError(
                    f"Cannot read local source import {'/'.join(parts)!r}: {error}"
                ) from error
            child, errors, checked_text = check_source(source)
            if errors or child.parse_failed:
                detail = ""
                if errors:
                    line, column = errors[0].span[:2]
                    detail = f":{line}:{column}: {errors[0].format()}"
                raise ValueError(
                    f"Invalid local source import {'/'.join(parts)!r}{detail}"
                )
            if module_shield(child) is not None:
                raise ValueError("A shield source must be launched as an entry module")
            digest = hashlib.sha256(raw).hexdigest()
            integrity = content_integrity(checked_text.encode("utf-8"))
            sources[parts] = child, digest, len(raw), integrity
        dependency = SourceModule(parts, child, digest, source_integrity=integrity)
        owner.imports[id(stmt)] = len(modules)
        modules.append(dependency)
        visit(dependency, (*stack, key))

    visit(root, (tuple(os.path.normcase(part) for part in entry_parts),))
    return directory, modules


def check_source_types(modules: list[SourceModule]) -> None:
    """Resolve checked exports in dependency order without evaluating initializers."""
    exports: dict[int, ModuleType] = {}
    checked_programs = set()
    for index in reversed(range(len(modules))):
        module = modules[index]
        program = module.program
        if id(program) in checked_programs:
            # Repeated imports reuse the cached source, not the declaration
            # identities of independently initialized module instances.
            instance = deepcopy(program)
            module.imports = {
                id(cloned): module.imports[id(original)]
                for original, cloned in zip(program.stmts, instance.stmts, strict=True)
                if id(original) in module.imports
            }
            module.program = instance
        checked_programs.add(id(program))
        import_types = {
            statement: exports[dependency]
            for statement, dependency in module.imports.items()
        }
        resolved: dict[tuple[int, str], dict[str, Type]] = {}
        checker = Checker(
            source_imports=import_types,
            annotation_leaves=resolved,
            alias_annotations=module.alias_annotations,
        )
        diagnostics = checker.check_all(module.program)
        if diagnostics:
            details = "\n".join(
                f"{module.path}:{issue.span[0]}:{issue.span[1]}: {issue.format()}"
                for issue in diagnostics
            )
            raise ValueError(f"Source type check failed\n{details}")
        module.annotation_leaves = resolved
        exports[index] = checker.module_type(module.path)
