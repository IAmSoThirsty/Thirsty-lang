"""Bounded resolution and verification for a project-local package catalog."""

from __future__ import annotations

import operator
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from utf.tarl.context import canonical_context_bytes
from utf.thirsty_lang.js_input import file_parts, read_file_bytes
from utf.thirsty_lang.package_manager import content_integrity

PREFIX = "pkg::"
CATALOG_LOCK_VERSION = 3
SIGNED_CATALOG_LOCK_VERSION = 4
MAX_PACKAGE_SOURCE = 256 * 1024
_MAX_CATALOG = 512 * 1024
_MAX_PACKAGES = 128
_MAX_EDGES = 64
_MAX_RELEASES = 1024
_MAX_CHOICES = 8192
_NUM = r"(?:0|[1-9][0-9]{0,7})"
_VERSION = re.compile(rf"({_NUM})\.({_NUM})\.({_NUM})")
_TERM = re.compile(rf"(>=|<=|==|>|<)?\s*({_VERSION.pattern})")
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_DIGEST = re.compile(r"sha256-[0-9a-f]{64}")
_PUBLISHER_KEY = re.compile(r"ed25519:([0-9a-f]{64})")
_RELEASE_SIGNATURE = re.compile(r"ed25519:([0-9a-f]{128})")
_RELEASE_DOMAIN = b"THIRSTY-PACKAGE-RELEASE\x00"
_OPERATORS = {
    "==": operator.eq,
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
}
Version = tuple[int, int, int]
Constraint = tuple[tuple[str, Version], ...]


def is_source_import(path: str) -> bool:
    return path.startswith(PREFIX) or path.endswith(".thirsty")


def _package_name(name: object) -> str:
    if not isinstance(name, str) or _NAME.fullmatch(name) is None:
        raise ValueError("Expected a lowercase package name")
    return name


def _version(text: object) -> Version:
    match = _VERSION.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError("Expected a stable package version MAJOR.MINOR.PATCH")
    return (int(match[1]), int(match[2]), int(match[3]))


def _constraint(text: object) -> Constraint:
    if not isinstance(text, str) or not 1 <= len(text) <= 256:
        raise ValueError("Expected a package version constraint")
    text = text.strip()
    if text == "*":
        return ()
    terms = text.split(",")
    if len(terms) > 8:
        raise ValueError("Too many terms in package version constraint")
    result = []
    for raw in terms:
        term = _TERM.fullmatch(raw.strip())
        if term is None:
            raise ValueError(f"Invalid package version constraint {text!r}")
        result.append((term[1] or "==", _version(term[2])))
    return tuple(result)


def _matches(version: Version, rule: Constraint) -> bool:
    return all(_OPERATORS[operation](version, bound) for operation, bound in rule)


def catalog_path(manifest: dict) -> tuple[str, ...] | None:
    if "registry" not in manifest:
        return None
    value = manifest["registry"]
    if (
        not isinstance(value, dict)
        or "catalog" not in value
        or set(value) - {"catalog", "trust"}
    ):
        raise ValueError("Registry must specify a project-local catalog")
    parts = file_parts(value["catalog"])
    if len(parts) < 2 or not parts[-1].endswith(".toml"):
        raise ValueError(
            "Registry catalog must be a TOML file in a dedicated subdirectory"
        )
    return parts


def publisher_keys(manifest: dict) -> dict[str, bytes] | None:
    """Read the consumer's package-name pins from a validated registry table."""
    registry = manifest.get("registry", {})
    if "trust" not in registry:
        return None
    trust = registry["trust"]
    if not isinstance(trust, dict) or not 1 <= len(trust) <= _MAX_PACKAGES:
        raise ValueError("Registry trust must contain 1 to 128 package publisher keys")
    keys = {}
    for name, text in trust.items():
        name = _package_name(name)
        match = _PUBLISHER_KEY.fullmatch(text) if isinstance(text, str) else None
        if match is None:
            raise ValueError(f"Invalid Ed25519 publisher key for package {name!r}")
        keys[name] = bytes.fromhex(match[1])
    return keys


def registry_dependencies(dependencies: dict) -> dict[str, Constraint]:
    selected = {}
    for name, spec in dependencies.items():
        if not isinstance(spec, dict) or "registry" not in spec:
            continue
        if spec["registry"] is not True or set(spec) != {"registry", "version"}:
            raise ValueError(
                f"Registry dependency {name!r} needs registry = true and version"
            )
        selected[_package_name(name)] = _constraint(spec["version"])
        if len(selected) > _MAX_PACKAGES:
            raise ValueError("Too many direct registry packages")
    return selected


def _digest(value: object) -> str:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise ValueError("Expected a lowercase SHA-256 package source digest")
    return value


@dataclass(frozen=True)
class Release:
    version: str
    order: Version
    path: tuple[str, ...]
    integrity: str
    dependencies: dict[str, str]
    constraints: dict[str, Constraint]
    signature: str | None

    def local_entry(self) -> dict[str, str]:
        return {
            "version": self.version,
            "resolved": "/".join(self.path),
            "integrity": self.integrity,
        }

    def lock_entry(self) -> dict:
        entry = {**self.local_entry(), "dependencies": self.dependencies}
        if self.signature is not None:
            entry["signature"] = self.signature
        return entry

    def signature_message(self, name: str) -> bytes:
        return _RELEASE_DOMAIN + canonical_context_bytes(
            {
                "format": "thirsty.package-release/v1",
                "name": name,
                "version": self.version,
                "integrity": self.integrity,
                "dependencies": self.dependencies,
            }
        )


def _release(
    version: str,
    parts: tuple[str, ...],
    digest: object,
    deps: object,
    signature: str | None,
) -> Release:
    if not parts[-1].endswith(".thirsty"):
        raise ValueError("Package source must be a portable .thirsty file")
    if not isinstance(deps, dict) or len(deps) > _MAX_EDGES:
        raise ValueError("Invalid package dependency table")
    constraints = {
        _package_name(name): _constraint(spec) for name, spec in deps.items()
    }
    return Release(
        version,
        _version(version),
        parts,
        _digest(digest),
        dict(sorted(deps.items())),
        constraints,
        signature,
    )


def _signature(value: object) -> str:
    if not isinstance(value, str) or _RELEASE_SIGNATURE.fullmatch(value) is None:
        raise ValueError("Expected a canonical Ed25519 package release signature")
    return value


def _verify_publisher(
    name: str, release: Release, keys: dict[str, bytes] | None
) -> None:
    if keys is None:
        if release.signature is not None:
            raise ValueError(f"Signed package {name!r} requires registry.trust pins")
        return
    key = keys.get(name)
    if key is None:
        raise ValueError(f"No trusted publisher key for package {name!r}")
    if release.signature is None:
        raise ValueError(f"Missing publisher signature for package {name!r}")
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(
            bytes.fromhex(release.signature.removeprefix("ed25519:")),
            release.signature_message(name),
        )
    except InvalidSignature:
        raise ValueError(
            f"Invalid publisher signature for {name!r} version {release.version!r}"
        ) from None


def _select(
    catalog: dict[str, list[Release]], direct: dict[str, Constraint]
) -> dict[str, Release]:
    attempts = 0

    def search(
        wanted: dict[str, tuple[Constraint, ...]], picked: dict[str, Release]
    ) -> dict[str, Release] | None:
        nonlocal attempts
        if len(wanted) > _MAX_PACKAGES:
            raise ValueError("Too many packages in the resolved dependency graph")
        if any(
            not all(_matches(release.order, rule) for rule in wanted[name])
            for name, release in picked.items()
        ):
            return None
        remaining = sorted(wanted.keys() - picked.keys())
        if not remaining:
            return picked
        name = remaining[0]
        for release in catalog.get(name, ()):
            attempts += 1
            if attempts > _MAX_CHOICES:
                raise ValueError("Package resolution exceeded its search budget")
            if not all(_matches(release.order, rule) for rule in wanted[name]):
                continue
            combined = wanted.copy()
            for dependency, rule in release.constraints.items():
                combined[dependency] = (*combined.get(dependency, ()), rule)
            result = search(combined, {**picked, name: release})
            if result is not None:
                return result
        return None

    result = search({name: (rule,) for name, rule in direct.items()}, {})
    if result is None:
        raise ValueError("No compatible version set for registry dependencies")
    return dict(sorted(result.items()))


@dataclass(frozen=True)
class LockedCatalog:
    catalog: tuple[str, ...]
    direct: frozenset[str]
    selected: dict[str, Release]
    owners: dict[tuple[str, ...], str]

    def is_reserved(self, parts: tuple[str, ...]) -> bool:
        directory = _fold(self.catalog[:-1])
        return _fold(parts[: len(directory)]) == directory

    def import_parts(
        self, requester: tuple[str, ...] | None, requested: str
    ) -> tuple[str, ...]:
        name = _package_name(requested.removeprefix(PREFIX))
        owner = self.owners.get(_fold(requester)) if requester is not None else None
        allowed = self.direct if owner is None else self.selected[owner].dependencies
        if requester is not None and owner is None and self.is_reserved(requester):
            raise ImportError("Unselected catalog source cannot import packages")
        if name not in allowed or name not in self.selected:
            raise ImportError(
                f"Package {name!r} is not a declared dependency of this source"
            )
        return self.selected[name].path


def _fold(parts: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(part.casefold() for part in parts)


def _locked_catalog(
    parts: tuple[str, ...], direct: dict[str, Constraint], selected: dict[str, Release]
) -> LockedCatalog:
    owners = {_fold(release.path): name for name, release in selected.items()}
    if len(owners) != len(selected):
        raise ValueError("Selected packages cannot share a source path")
    return LockedCatalog(parts, frozenset(direct), selected, owners)


def _catalog_releases(
    root: Path, path: tuple[str, ...]
) -> tuple[dict[str, list[Release]], str]:
    raw = read_file_bytes(path, _MAX_CATALOG, root=root)
    data = tomllib.loads(raw.decode("utf-8"))
    packages = data.get("packages")
    if set(data) != {"packages"} or not isinstance(packages, dict):
        raise ValueError("Registry catalog must contain a packages table")
    catalog: dict[str, list[Release]] = {}
    owners: set[tuple[str, ...]] = set()
    for name, releases in packages.items():
        _package_name(name)
        if not isinstance(releases, dict) or not releases:
            raise ValueError(f"Package {name!r} must list releases")
        available = []
        for version, spec in releases.items():
            if len(owners) >= _MAX_RELEASES:
                raise ValueError("Too many catalog releases")
            if (
                not isinstance(spec, dict)
                or not {"source", "integrity"} <= spec.keys()
                or (spec.keys() - {"source", "integrity", "dependencies", "signature"})
            ):
                raise ValueError(
                    f"Invalid catalog entry for {name!r} version {version!r}"
                )
            parts = (*path[:-1], *file_parts(spec["source"]))
            # Apply path length and component limits to the concatenated path.
            file_parts("/".join(parts))
            key = _fold(parts)
            if key in owners:
                raise ValueError("Catalog releases cannot share a source path")
            owners.add(key)
            available.append(
                _release(
                    version,
                    parts,
                    spec["integrity"],
                    spec.get("dependencies", {}),
                    _signature(spec["signature"]) if "signature" in spec else None,
                )
            )
        catalog[name] = sorted(available, key=lambda item: item.order, reverse=True)
    return catalog, content_integrity(raw)


def resolve_catalog(
    root: Path,
    path: tuple[str, ...],
    direct: dict[str, Constraint],
    keys: dict[str, bytes] | None = None,
) -> tuple[LockedCatalog, str]:
    catalog, digest = _catalog_releases(root, path)
    selected = _select(catalog, direct)
    for name, release in selected.items():
        _verify_publisher(name, release, keys)
    return _locked_catalog(path, direct, selected), digest


def sign_package_release(catalog: Path, name: str, version: str, key_path: Path) -> str:
    """Sign an existing catalog release after verifying its local source bytes."""
    from utf.thirsty_lang.artifact_signature import load_artifact_signer

    name = _package_name(name)
    requested = _version(version)
    path = file_parts(catalog.name)
    if len(path) != 1 or not path[0].endswith(".toml"):
        raise ValueError("Expected a package catalog .toml file")
    root = catalog.parent.resolve(strict=True)
    releases, _ = _catalog_releases(root, path)
    for release in releases.get(name, ()):
        if release.order == requested:
            read_package_source(root, release)
            key = load_artifact_signer(key_path)
            signed = key.private_key().sign(release.signature_message(name))
            return "ed25519:" + signed.hex()
    raise ValueError(f"Package {name!r} version {version!r} is absent from the catalog")


def read_locked_catalog(lock: dict, manifest: dict) -> LockedCatalog:
    path = catalog_path(manifest)
    dependencies = manifest.get("dependencies", {})
    if path is None or not isinstance(dependencies, dict):
        raise ValueError("A package lock requires its registry manifest")
    direct = registry_dependencies(dependencies)
    keys = publisher_keys(manifest)
    lock_version = (
        SIGNED_CATALOG_LOCK_VERSION if keys is not None else CATALOG_LOCK_VERSION
    )
    if lock.get("lockfile_version") != lock_version:
        raise ValueError(
            f"This registry manifest requires lockfile version {lock_version}"
        )
    recorded = lock.get("registry")
    selected = lock.get("packages")
    if (
        not isinstance(recorded, dict)
        or set(recorded) != {"catalog", "integrity"}
        or recorded["catalog"] != "/".join(path)
        or not isinstance(selected, dict)
        or len(selected) > _MAX_PACKAGES
    ):
        raise ValueError("Invalid locked package tables")
    _digest(recorded["integrity"])
    fields = {"version", "resolved", "integrity", "dependencies"}
    if keys is not None:
        fields.add("signature")
    result: dict[str, Release] = {}
    for name, entry in selected.items():
        _package_name(name)
        if not isinstance(entry, dict) or set(entry) != fields:
            raise ValueError("Invalid locked package entry")
        parts = file_parts(entry["resolved"])
        if len(parts) <= len(path) - 1 or parts[: len(path) - 1] != path[:-1]:
            raise ValueError("Locked package source escapes its catalog directory")
        candidate = _release(
            entry["version"],
            parts,
            entry["integrity"],
            entry["dependencies"],
            _signature(entry["signature"]) if keys is not None else None,
        )
        _verify_publisher(name, candidate, keys)
        result[name] = candidate

    reached: set[str] = set()
    pending = list(direct.items())
    while pending:
        name, rule = pending.pop()
        release = result.get(name)
        if release is None or not _matches(release.order, rule):
            raise ValueError(
                f"Locked package {name!r} does not satisfy its dependency constraint"
            )
        if name not in reached:
            reached.add(name)
            pending.extend(release.constraints.items())
    if reached != result.keys():
        raise ValueError("Lock contains packages outside the manifest dependency graph")

    view = _locked_catalog(path, direct, result)
    for name in direct:
        if lock["dependencies"].get(name) != result[name].local_entry():
            raise ValueError(
                "Locked direct dependency differs from its selected package"
            )
    return view


def read_package_source(root: Path, release: Release) -> bytes:
    data = read_file_bytes(release.path, MAX_PACKAGE_SOURCE, root=root)
    if content_integrity(data) != release.integrity:
        raise ValueError(
            f"Package source integrity check failed: {'/'.join(release.path)}"
        )
    return data
