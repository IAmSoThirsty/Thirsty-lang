"""Publisher signatures for offline catalog packages."""

import json
from copy import deepcopy

import pytest

from utf.tarl.keystore import ROLE_ARTIFACT_SIGNER, generate
from utf.thirsty_lang.package_catalog import sign_package_release
from utf.thirsty_lang.package_manager import PackageManager

from .test_js_source_modules import launch, write
from .test_package_catalog import approve, manifest, release


def publisher(root, name):
    key = generate(name, ROLE_ARTIFACT_SIGNER)
    path = root / (name + ".key")
    key.write(str(path), include_private=True)
    return path, "ed25519:" + key.public_bytes().hex()


def add_signature(description, field):
    first, separator, tail = description.partition("\n[")
    if not separator:
        return description + field + "\n"
    return first + "\n" + field + separator + tail


@pytest.fixture
def published_packages(tmp_path):
    return signed_package_project(tmp_path)


def signed_package_project(tmp_path):
    alpha, alpha_path = release(
        tmp_path,
        "alpha",
        "1.0.0",
        'import "pkg::beta" as beta\ndrink result = beta.value + 1\n',
        {"beta": "2.0.0"},
    )
    beta, beta_path = release(tmp_path, "beta", "2.0.0", "drink value: Int = 41\n")
    catalog = write(tmp_path / "vendor/catalog.toml", alpha + "\n" + beta)
    alpha_key, alpha_public = publisher(tmp_path, "alpha")
    beta_key, beta_public = publisher(tmp_path, "beta")
    alpha_field = launch(
        tmp_path, "package-sign", catalog, "alpha", "1.0.0", "--key-file", alpha_key
    ).stdout.strip()
    beta_field = launch(
        tmp_path, "package-sign", catalog, "beta", "2.0.0", "--key-file", beta_key
    ).stdout.strip()
    write(
        catalog,
        add_signature(alpha, alpha_field) + "\n" + add_signature(beta, beta_field),
    )
    project = manifest(tmp_path, {"alpha": "*"})
    with project.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(
            f'\n[registry.trust]\nalpha = "{alpha_public}"\nbeta = "{beta_public}"\n'
        )
    entry = write(
        tmp_path / "src/main.thirsty",
        'import "pkg::alpha" as alpha\npour alpha.result\n',
    )
    return catalog, entry, approve(tmp_path, alpha_path, beta_path)


def test_signed_packages_run_on_both_hosts_offline(tmp_path, published_packages):
    catalog, entry, rules = published_packages
    launch(tmp_path, "lock")
    lock_path = tmp_path / "thirsty.lock"
    original = lock_path.read_bytes()
    record = json.loads(original)
    assert record["lockfile_version"] == 4
    assert set(record["packages"]) == {"alpha", "beta"}
    assert all(
        release["signature"].startswith("ed25519:")
        for release in record["packages"].values()
    )
    launch(tmp_path, "lock")
    assert lock_path.read_bytes() == original

    write(catalog, "catalog deliberately unavailable")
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
    launch(
        tmp_path,
        "run-js",
        entry.with_suffix(".js"),
        "--locked",
        "--policy",
        rules,
        "--authority",
        "reader",
        output="42\n",
    )


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("key", "Invalid publisher signature"),
        ("omit-key", "No trusted publisher key"),
        ("omit-signature", "Missing publisher signature"),
    ],
)
def test_signed_resolution_preserves_existing_lock(
    tmp_path, published_packages, change, expected
):
    catalog, _, _ = published_packages
    launch(tmp_path, "lock")
    lock_path = tmp_path / "thirsty.lock"
    original = lock_path.read_bytes()
    project = tmp_path / "thirsty.toml"
    config = project.read_text(encoding="utf-8")
    if change == "key":
        _, replacement = publisher(tmp_path, "other")
        write(project, config.rsplit("beta = ", 1)[0] + f'beta = "{replacement}"\n')
    elif change == "omit-key":
        write(project, config.rsplit("beta = ", 1)[0])
    else:
        index = catalog.read_text(encoding="utf-8")
        write(catalog, index.rsplit("signature = ", 1)[0])

    launch(tmp_path, "lock", code=1, error=expected)
    assert lock_path.read_bytes() == original


def test_signed_lock_binds_package_metadata(tmp_path, published_packages):
    launch(tmp_path, "lock")
    pm = PackageManager(str(tmp_path))
    original = pm.parse_lock()
    assert not pm.verify_integrity()

    pm.lock = deepcopy(original)
    pm.lock["packages"]["alpha"]["dependencies"]["beta"] = ">=2.0.0"
    assert "Invalid publisher signature" in pm.verify_integrity()[0]["computed"]

    pm.lock = deepcopy(original)
    pm.lock["lockfile_version"] = 3
    assert "requires lockfile version 4" in pm.verify_integrity()[0]["computed"]


def test_package_sign_requires_matching_source_digest(tmp_path):
    description, source = release(tmp_path, "alpha", "1.0.0", "drink value = 7\n")
    catalog = write(tmp_path / "vendor/catalog.toml", description)
    path, _ = publisher(tmp_path, "alpha")
    write(source, "drink value = 8\n")
    with pytest.raises(ValueError, match="Package source integrity check failed"):
        sign_package_release(catalog, "alpha", "1.0.0", path)
