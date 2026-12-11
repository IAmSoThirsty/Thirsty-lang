"""Local dependency management with versioned, content-bound lockfiles.

Dependencies may refer to bundled stdlib, project source, or a local versioned
package catalog. Older lockfile v1 digests do not identify actual source bytes.
"""

import hashlib
import json
import os
import platform
import tomllib
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any

from utf.thirsty_lang.source_limits import read_source_bytes

if TYPE_CHECKING:
    from utf.thirsty_lang.package_catalog import LockedCatalog

LOCKFILE_VERSION = 2


def content_integrity(content: bytes) -> str:
    return "sha256-" + hashlib.sha256(content).hexdigest()


def runtime_source_integrity() -> str:
    """Hash bundled source independently of the host Python implementation."""
    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix().encode("utf-8")
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return "sha256-" + digest.hexdigest()


def runtime_integrity() -> str:
    """Bind bundled Python source and the Python runtime version."""
    content = json.dumps(
        [
            platform.python_implementation(),
            platform.python_version(),
            runtime_source_integrity(),
        ],
        separators=(",", ":"),
    ).encode("utf-8")
    return content_integrity(content)


def project_sources(root: Path, excluded: tuple[str, ...] = ()) -> dict[str, str]:
    """Hash local source inventory, excluding hidden/generated environments."""
    sources = {}
    excluded_names = tuple(part.casefold() for part in excluded)
    for directory, children, files in os.walk(root, followlinks=False):
        directory_parts = Path(directory).relative_to(root).parts
        children[:] = sorted(
            child
            for child in children
            if not child.startswith(".")
            and child not in {"build", "dist", "__pycache__"}
            and not (Path(directory) / child).is_symlink()
            and tuple(part.casefold() for part in (*directory_parts, child))
            != excluded_names
        )
        for filename in sorted(files):
            path = Path(directory) / filename
            if path.suffix != ".thirsty":
                continue
            resolved = path.resolve()
            if not resolved.is_relative_to(root):
                raise ValueError(f"Source escapes project root: {path}")
            sources[path.relative_to(root).as_posix()] = content_integrity(
                read_source_bytes(path)
            )
    return sources


def _read_json_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate lockfile key: {key}")
        result[key] = value
    return result


def read_lock(path: Path) -> dict:
    value = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_read_json_object
    )
    if not isinstance(value, dict):
        raise ValueError("Lockfile must contain an object")
    return value


class PackageManager:
    """Manage a project manifest and content-based local dependency lock."""

    def __init__(self, project_root: str = "."):
        self.project_root = project_root
        self.manifest_path = os.path.join(project_root, "thirsty.toml")
        self.lock_path = os.path.join(project_root, "thirsty.lock")
        self.manifest: dict = {}
        self.lock: dict = {}
        self.verified_catalog: LockedCatalog | None = None

    def parse_manifest(self, path: str | None = None) -> dict:
        if path:
            self.manifest_path = path
        if not os.path.exists(self.manifest_path):
            self.manifest = {}
            return self.manifest
        self.manifest = self._parse_toml(
            Path(self.manifest_path).read_text(encoding="utf-8")
        )
        return self.manifest

    def _parse_toml(self, content: str) -> dict:
        return tomllib.loads(content)

    def _parse_toml_value(self, raw: str) -> object:
        return tomllib.loads("value = " + raw)["value"]

    def parse_lock(self, path: str | None = None) -> dict:
        if path:
            self.lock_path = path
        if not os.path.exists(self.lock_path):
            self.lock = {}
        else:
            self.lock = read_lock(Path(self.lock_path))
        return self.lock

    def _dependency_entry(self, name: str, spec: object, runtime: str) -> dict:
        from utf.thirsty_lang.module_system import STDLIB_MODULES

        root = Path(self.project_root).resolve()
        module = name if name.startswith("thirst::") else "thirst::" + name
        if (
            module in STDLIB_MODULES
            and isinstance(spec, str)
            and not spec.endswith(".thirsty")
        ):
            return {"version": str(spec), "resolved": module, "integrity": runtime}
        if isinstance(spec, dict) and set(spec) - {"path", "version"}:
            raise ValueError(
                f"Dependency '{name}' has unsupported specification fields"
            )
        path_spec = spec.get("path") if isinstance(spec, dict) else spec
        if not isinstance(path_spec, str) or not path_spec.endswith(".thirsty"):
            # The existing API also accepts a source pathname as its name.
            path_spec = name if name.endswith(".thirsty") else None
        if path_spec is None:
            raise ValueError(
                f"Unresolved dependency '{name}': use a local .thirsty path; remote registry resolution is unavailable"
            )
        path = (root / path_spec).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(
                f"Dependency '{name}' must be an existing project-local source file"
            )
        return {
            "version": str(spec.get("version", "*")) if isinstance(spec, dict) else "*",
            "resolved": path.relative_to(root).as_posix(),
            "integrity": content_integrity(read_source_bytes(path)),
        }

    def generate_lock(self, dependencies: dict | None = None) -> dict:
        from utf.thirsty_lang.package_catalog import (
            CATALOG_LOCK_VERSION,
            SIGNED_CATALOG_LOCK_VERSION,
            catalog_path,
            publisher_keys,
            read_package_source,
            registry_dependencies,
            resolve_catalog,
        )

        if dependencies is None:
            dependencies = self.manifest.get("dependencies", {})
        if not isinstance(dependencies, dict):
            raise ValueError("Manifest dependencies must be a table")
        root = Path(self.project_root).resolve()
        runtime = runtime_integrity()
        manifest = Path(self.manifest_path)
        manifest_bytes = manifest.read_bytes() if manifest.exists() else None
        registry = catalog_path(self.manifest)
        direct = registry_dependencies(dependencies)
        if direct and registry is None:
            raise ValueError("Registry dependencies require a catalog in thirsty.toml")
        catalog = None
        lock_version = LOCKFILE_VERSION
        packages = {}
        entries = {
            name: self._dependency_entry(name, spec, runtime)
            for name, spec in dependencies.items()
            if name not in direct
        }
        if registry is not None:
            if manifest_bytes is None:
                raise ValueError("Registry resolution requires a saved thirsty.toml")
            current = tomllib.loads(manifest_bytes.decode("utf-8"))
            if (
                catalog_path(current) != registry
                or current.get("dependencies", {}) != dependencies
            ):
                raise ValueError(
                    "Registry or dependencies differ from the saved thirsty.toml"
                )
            keys = publisher_keys(current)
            catalog, catalog_digest = resolve_catalog(root, registry, direct, keys)
            lock_version = (
                SIGNED_CATALOG_LOCK_VERSION
                if keys is not None
                else CATALOG_LOCK_VERSION
            )
            for name, release in catalog.selected.items():
                read_package_source(root, release)
                packages[name] = release.lock_entry()
            for name in direct:
                entries[name] = catalog.selected[name].local_entry()
            for name, entry in entries.items():
                if name not in direct and catalog.is_reserved(
                    tuple(entry["resolved"].split("/"))
                ):
                    raise ValueError(
                        "A project-local dependency cannot use the catalog directory"
                    )
        sources = project_sources(root, registry[:-1] if registry else ())
        for entry in (*entries.values(), *packages.values()):
            if not entry["resolved"].startswith("thirst::"):
                sources[entry["resolved"]] = entry["integrity"]
        self.lock = {
            "lockfile_version": lock_version,
            "runtime_integrity": runtime,
            "manifest_integrity": (
                content_integrity(manifest_bytes)
                if manifest_bytes is not None
                else None
            ),
            "dependencies": dict(sorted(entries.items()))
            if catalog is not None
            else entries,
            "sources": dict(sorted(sources.items()))
            if catalog is not None
            else sources,
        }
        if registry is not None:
            self.lock["registry"] = {
                "catalog": "/".join(registry),
                "integrity": catalog_digest,
            }
            self.lock["packages"] = packages
        return self.lock

    def _compute_integrity(self, name: str, version: str) -> str:
        return str(
            self._dependency_entry(name, version, runtime_integrity())["integrity"]
        )

    def write_lock(self, path: str | None = None) -> bool:
        if path:
            self.lock_path = path
        target = Path(self.lock_path)
        temporary = None
        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f".{target.name}.",
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(json.dumps(self.lock, indent=2) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
            temporary = None
            return True
        except OSError:
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def verify_integrity(self) -> list[dict]:
        from utf.thirsty_lang.package_catalog import (
            CATALOG_LOCK_VERSION,
            SIGNED_CATALOG_LOCK_VERSION,
            read_locked_catalog,
            read_package_source,
        )

        self.verified_catalog = None
        violations = []
        root = Path(self.project_root).resolve()

        def mismatch(name: str, expected: object, computed: object) -> None:
            if expected != computed:
                violations.append(
                    {"name": name, "expected": expected, "computed": computed}
                )

        version = self.lock.get("lockfile_version")
        if type(version) is not int or version not in (
            LOCKFILE_VERSION,
            CATALOG_LOCK_VERSION,
            SIGNED_CATALOG_LOCK_VERSION,
        ):
            return [
                {
                    "name": "lockfile_version",
                    "expected": LOCKFILE_VERSION,
                    "computed": self.lock.get("lockfile_version"),
                }
            ]
        runtime = runtime_integrity()
        mismatch("runtime", self.lock.get("runtime_integrity"), runtime)
        manifest = Path(self.manifest_path)
        manifest_bytes = manifest.read_bytes() if manifest.exists() else None
        mismatch(
            "manifest",
            self.lock.get("manifest_integrity"),
            content_integrity(manifest_bytes) if manifest_bytes is not None else None,
        )
        sources = self.lock.get("sources")
        deps = self.lock.get("dependencies")
        if not isinstance(sources, dict) or not isinstance(deps, dict):
            return violations + [
                {
                    "name": "lockfile_structure",
                    "expected": "source/dependency tables",
                    "computed": "invalid",
                }
            ]
        try:
            local_manifest = tomllib.loads((manifest_bytes or b"").decode("utf-8"))
            if version == LOCKFILE_VERSION and "registry" in local_manifest:
                registry = local_manifest["registry"]
                required = (
                    SIGNED_CATALOG_LOCK_VERSION
                    if isinstance(registry, dict) and "trust" in registry
                    else CATALOG_LOCK_VERSION
                )
                raise ValueError(
                    f"A registry manifest requires lockfile version {required}"
                )
            catalog = (
                read_locked_catalog(self.lock, local_manifest)
                if version in (CATALOG_LOCK_VERSION, SIGNED_CATALOG_LOCK_VERSION)
                else None
            )
        except ValueError as error:
            mismatch("registry", "valid locked package graph", str(error))
            return violations
        checked_packages: dict[str, str | None] = {}
        if catalog is not None:
            for package, release in catalog.selected.items():
                name = "/".join(release.path)
                mismatch(name, release.integrity, sources.get(name))
                try:
                    read_package_source(root, release)
                    checked_packages[name] = release.integrity
                except (OSError, ValueError) as error:
                    mismatch(package, release.integrity, str(error))
                    checked_packages[name] = None
        for name, expected in sources.items():
            if catalog is not None and catalog.is_reserved(tuple(name.split("/"))):
                if name not in checked_packages:
                    mismatch(name, "selected package source", "unselected")
                continue
            path = (root / name).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                mismatch(name, expected, None)
            else:
                mismatch(name, expected, content_integrity(read_source_bytes(path)))
        for name, entry in deps.items():
            if not isinstance(entry, dict) or not isinstance(
                entry.get("resolved"), str
            ):
                violations.append(
                    {
                        "name": name,
                        "expected": "resolved dependency",
                        "computed": "invalid",
                    }
                )
                continue
            target = entry["resolved"]
            if target.startswith("thirst::"):
                from utf.thirsty_lang.module_system import STDLIB_MODULES

                computed = runtime if target in STDLIB_MODULES else None
            elif catalog is not None and catalog.is_reserved(tuple(target.split("/"))):
                computed = (
                    checked_packages.get(target) if name in catalog.direct else None
                )
            else:
                path = (root / target).resolve()
                computed = (
                    content_integrity(read_source_bytes(path))
                    if path.is_relative_to(root) and path.is_file()
                    else None
                )
                if target not in sources:
                    violations.append(
                        {
                            "name": name,
                            "expected": "locked source",
                            "computed": "missing",
                        }
                    )
            mismatch(name, entry.get("integrity"), computed)
        if not violations:
            self.verified_catalog = catalog
        return violations

    def add_dependency(self, name: str, version_spec: str = "*") -> bool:
        self._dependency_entry(name, version_spec, runtime_integrity())
        self.manifest.setdefault("dependencies", {})[name] = version_spec
        return self._write_manifest()

    def remove_dependency(self, name: str) -> bool:
        deps = self.manifest.get("dependencies", {})
        if name not in deps:
            return False
        del deps[name]
        return self._write_manifest()

    def _write_manifest(self) -> bool:
        try:
            Path(self.manifest_path).write_text(
                self._format_toml(self.manifest), encoding="utf-8"
            )
            return True
        except (OSError, TypeError, ValueError):
            return False

    def _format_toml(self, data: dict, prefix: str = "") -> str:
        from utf.thirsty_lang.module_system import dump_toml

        if prefix:
            raise ValueError(
                "TOML prefix formatting is unsupported; pass a nested mapping"
            )
        return dump_toml(data)

    def audit_dependencies(self) -> list[dict]:
        self.parse_manifest()
        self.parse_lock()
        issues = []
        manifest_deps = self.manifest.get("dependencies", {})
        lock_deps = self.lock.get("dependencies", {})
        for name in manifest_deps:
            if name not in lock_deps:
                issues.append(
                    {
                        "type": "missing_lock",
                        "name": name,
                        "message": f"Dependency '{name}' is absent from lockfile",
                    }
                )
        for name in lock_deps:
            if name not in manifest_deps:
                issues.append(
                    {
                        "type": "orphan_lock",
                        "name": name,
                        "message": f"Dependency '{name}' is absent from manifest",
                    }
                )
        for violation in self.verify_integrity():
            issues.append(
                {
                    "type": "integrity_mismatch",
                    "name": violation["name"],
                    "message": f"Content integrity mismatch for '{violation['name']}'",
                }
            )
        return issues


def create_thirsty_toml(
    project_dir: str, name: str, version: str = "0.1.0", *, mode: str = "governed"
) -> str:
    from utf.thirsty_lang.execution import resolve_execution_mode
    from utf.thirsty_lang.module_system import dump_toml

    resolve_execution_mode(mode)

    path = os.path.join(project_dir, "thirsty.toml")
    Path(path).write_text(
        dump_toml(
            {
                "package": {
                    "name": name,
                    "version": version,
                    "thirsty-version": "1.0",
                    "mode": mode,
                },
                "dependencies": {},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def create_thirsty_lock(project_dir: str) -> str:
    manager = PackageManager(project_dir)
    manager.parse_manifest()
    manager.generate_lock()
    if not manager.write_lock():
        raise OSError("Could not write thirsty.lock")
    return manager.lock_path
