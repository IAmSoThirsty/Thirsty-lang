"""Resolve a bounded offline package graph and execute it on both hosts."""

import json

import pytest

from utf.thirsty_lang.module_system import resolve_import
from utf.thirsty_lang.package_manager import PackageManager, content_integrity

from .test_js_source_modules import launch, write


def release(root, package, version, source, requirements=None):
    relative = f"{package}/{version}/main.thirsty"
    path = write(root / "vendor" / relative, source)
    identity = f'packages.{package}."{version}"'
    lines = [
        f"[{identity}]",
        f'source = "{relative}"',
        f'integrity = "{content_integrity(path.read_bytes())}"',
    ]
    if requirements:
        lines.append(f"[{identity}.dependencies]")
        lines.extend(f'{name} = "{spec}"' for name, spec in requirements.items())
    return "\n".join(lines) + "\n", path


def manifest(root, requirements):
    return write(
        root / "thirsty.toml",
        '[registry]\ncatalog = "vendor/catalog.toml"\n\n[dependencies]\n'
        + "".join(
            f'{name} = {{ registry = true, version = "{rule}" }}\n'
            for name, rule in requirements.items()
        ),
    )


def approve(root, *sources):
    targets = ", ".join(json.dumps(str(path)) for path in sources)
    return write(
        root / "launch.tarl",
        f'when action == "import" and target in [{targets}] => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )


def generate(root):
    manager = PackageManager(str(root))
    manager.parse_manifest()
    return manager.generate_lock()


def test_locked_hosts_run_after_catalog_is_unavailable(tmp_path):
    alpha_source = 'import "pkg::shared" as shared\ndrink result = shared.value + 1\n'
    alpha1, alpha_path = release(
        tmp_path, "alpha", "1.1.0", alpha_source, {"shared": ">=1.0.0,<2.0.0"}
    )
    alpha2, _ = release(tmp_path, "alpha", "2.0.0", alpha_source, {"shared": ">=2.0.0"})
    beta, _ = release(
        tmp_path, "beta", "1.0.0", "drink value = 5\n", {"shared": "1.4.0"}
    )
    old, shared_path = release(tmp_path, "shared", "1.4.0", "drink value: Int = 40\n")
    newest, unused = release(tmp_path, "shared", "2.0.0", "drink value: Int = 90\n")
    catalog = write(
        tmp_path / "vendor/catalog.toml", newest + alpha2 + old + beta + alpha1
    )
    manifest(tmp_path, {"alpha": "*", "beta": "1.0.0"})
    entry = write(
        tmp_path / "src/main.thirsty",
        'import "pkg::alpha" as alpha\npour alpha.result + 1\n',
    )
    rules = approve(tmp_path, alpha_path, shared_path)
    launch(tmp_path, "lock")
    lock_path = tmp_path / "thirsty.lock"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    assert lock["lockfile_version"] == 3
    assert lock["packages"]["alpha"]["version"] == "1.1.0"
    assert lock["packages"]["shared"]["version"] == "1.4.0"
    assert unused.relative_to(tmp_path).as_posix() not in lock["sources"]
    original_lock = lock_path.read_bytes()
    assert generate(tmp_path) == lock
    launch(tmp_path, "lock")
    assert lock_path.read_bytes() == original_lock

    write(catalog, "catalog is no longer usable")
    launch(tmp_path, "check", entry, "--locked")
    launch(
        tmp_path,
        "run",
        entry,
        "--locked",
        "--policy",
        rules,
        "--authority",
        "reader",
        output="Lockfile verified. Content integrity checks enabled.\n42\n",
    )
    launch(tmp_path, "build", entry, "--locked", "--policy", rules)
    artifact = entry.with_suffix(".js")
    launch(
        tmp_path,
        "run-js",
        artifact,
        "--locked",
        "--policy",
        rules,
        "--authority",
        "reader",
        output="42\n",
    )

    write(shared_path, "drink value = 0\n")
    for command, path in (("run", entry), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            path,
            "--locked",
            "--policy",
            rules,
            "--authority",
            "reader",
            code=1,
            error="integrity check failed",
        )


def test_alias_does_not_replace_import_admission(tmp_path):
    description, module = release(tmp_path, "alpha", "1.0.0", 'pour "not permitted"\n')
    write(tmp_path / "vendor/catalog.toml", description)
    manifest(tmp_path, {"alpha": "*"})
    entry = write(tmp_path / "main.thirsty", 'import "pkg::alpha" as alpha\n')
    rules = approve(tmp_path, tmp_path / "different.thirsty")
    launch(tmp_path, "lock")
    launch(tmp_path, "build", entry, "--locked", "--policy", rules)
    for host, path in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            path,
            "--locked",
            "--policy",
            rules,
            "--authority",
            "reader",
            code=2,
            error=str(module),
            output=(
                "Lockfile verified. Content integrity checks enabled.\n"
                if host == "run"
                else ""
            ),
        )


@pytest.mark.parametrize("requested", ["pkg::beta", "../beta/1.0.0/main.thirsty"])
def test_catalog_source_cannot_use_undeclared_edges(tmp_path, requested):
    description, alpha = release(
        tmp_path, "alpha", "1.0.0", f'import "{requested}" as beta\n'
    )
    beta, beta_path = release(tmp_path, "beta", "1.0.0", 'pour "unexpected"\n')
    write(tmp_path / "vendor/catalog.toml", description + beta)
    manifest(tmp_path, {"alpha": "*", "beta": "*"})
    entry = write(tmp_path / "main.thirsty", 'import "pkg::alpha" as alpha\n')
    rules = approve(tmp_path, alpha, beta_path)
    launch(tmp_path, "lock")
    for host in ("run", "build"):
        options = ("--authority", "reader") if host == "run" else ()
        launch(
            tmp_path,
            host,
            entry,
            "--locked",
            "--policy",
            rules,
            *options,
            code=1,
            error=(
                "declared dependency"
                if requested.startswith("pkg::")
                else "require a declared"
            ),
        )
    assert not entry.with_suffix(".js").exists()


def test_unlocked_package_import_refuses_the_module(tmp_path):
    description, alpha = release(tmp_path, "alpha", "1.0.0", 'pour "unexpected"\n')
    write(tmp_path / "vendor/catalog.toml", description)
    manifest(tmp_path, {"alpha": "*"})
    entry = write(tmp_path / "main.thirsty", 'import "pkg::alpha" as alpha\n')
    rules = approve(tmp_path, alpha)
    launch(tmp_path, "lock")
    launch(
        tmp_path,
        "run",
        entry,
        "--policy",
        rules,
        "--authority",
        "reader",
        code=1,
        output="",
        error="verified registry lock",
    )
    launch(
        tmp_path, "build", entry, "--policy", rules, code=1, error="require --locked"
    )


@pytest.mark.parametrize("kind", ["constraint", "digest", "escape"])
def test_failed_resolution_preserves_existing_lock(tmp_path, kind):
    description, _ = release(tmp_path, "alpha", "1.0.0", "drink value = 3\n")
    index = write(tmp_path / "vendor/catalog.toml", description)
    manifest(tmp_path, {"alpha": "1.0.0"})
    launch(tmp_path, "lock")
    lock = tmp_path / "thirsty.lock"
    original = lock.read_bytes()
    if kind == "constraint":
        manifest(tmp_path, {"alpha": ">=2.0.0"})
        error = "No compatible version set"
    elif kind == "digest":
        write(index, description.rsplit("sha256-", 1)[0] + "sha256-" + "0" * 64 + '"\n')
        error = "Package source integrity check failed"
    else:
        write(
            index, description.replace("alpha/1.0.0/main.thirsty", "../outside.thirsty")
        )
        error = "Expected a portable relative file path"
    launch(tmp_path, "lock", code=1, error=error)
    assert lock.read_bytes() == original


def test_reader_rejects_inconsistent_locked_direct_entry(tmp_path):
    description, _ = release(tmp_path, "alpha", "1.0.0", "drink value = 3\n")
    write(tmp_path / "vendor/catalog.toml", description)
    manifest(tmp_path, {"alpha": "*"})
    lock = generate(tmp_path)
    lock["dependencies"]["alpha"]["version"] = "9.0.0"
    pm = PackageManager(str(tmp_path))
    pm.lock = lock
    assert any(item["name"] == "registry" for item in pm.verify_integrity())


def test_registry_manifest_rejects_a_legacy_lock(tmp_path):
    description, _ = release(tmp_path, "alpha", "1.0.0", "drink value = 3\n")
    write(tmp_path / "vendor/catalog.toml", description)
    manifest(tmp_path, {"alpha": "*"})
    lock = generate(tmp_path)
    lock["lockfile_version"] = 2
    del lock["registry"]
    del lock["packages"]

    pm = PackageManager(str(tmp_path))
    pm.lock = lock
    violations = pm.verify_integrity()
    assert any("requires lockfile version 3" in item["computed"] for item in violations)


def test_embedded_resolver_uses_catalog_entry_routes(tmp_path, monkeypatch):
    description, module = release(tmp_path, "alpha", "1.0.0", "drink value = 3\n")
    write(tmp_path / "vendor/catalog.toml", description)
    manifest(tmp_path, {"alpha": "*"})
    project_source = write(tmp_path / "project.thirsty", "drink value = 5\n")
    manager = PackageManager(str(tmp_path))
    manager.parse_manifest()
    manager.generate_lock()
    assert manager.write_lock()
    monkeypatch.chdir(tmp_path)

    assert resolve_import(str(project_source), locked=True) == {"value": 5}
    with pytest.raises(ImportError, match="Catalog sources require a declared"):
        resolve_import(str(module), locked=True)
