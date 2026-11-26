"""Governed file metadata uses the existing broker and portable value types."""

import io
import json
import shutil
import sys

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.thirsty_lang import js_input, js_policy
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED

from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held file metadata hosts"
)

IMPORT = 'import "thirst::fs" as fs\n'


def request(op, path, policy="when true => ALLOW", *, effects=None):
    fields = {"op": op, "value": path, "authority": "metadata", "policy": policy}
    if effects is not None:
        fields["effects"] = effects
    raw = json.dumps(fields)
    output, error = io.BytesIO(), io.StringIO()
    code = js_policy._serve(
        io.BytesIO(raw.encode("utf-8")), output, error, private_json=True
    )
    return code, output.getvalue(), error.getvalue()


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required")
def test_both_hosts_use_metadata_values_and_exact_effect_targets(tmp_path):
    write(tmp_path / "inputs" / "sample.txt", "synthetic fixture")
    entry = write(
        tmp_path / "main.thirsty",
        IMPORT + """glass names() effects [read "thirst::fs.list_dir:inputs"] {
    return fs.list_dir("inputs")
}
drink entries: Reservoir[String] = names()
thirsty (fs.exists(".") and fs.exists("inputs/sample.txt")) {
    pour entries[0]
}
thirsty (fs.exists("inputs/missing.txt")) { pour "unexpected file" }
""",
    )
    policy = write(
        tmp_path / "policy.tarl",
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        'when action == "read" and target in ["thirst::fs.exists:.", '
        '"thirst::fs.exists:inputs/sample.txt", "thirst::fs.exists:inputs/missing.txt", '
        '"thirst::fs.list_dir:inputs"] => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    launch(tmp_path, "build", entry, "--target", "js", "--policy", policy)
    for host, path in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            path,
            "--policy",
            policy,
            "--authority",
            "metadata",
            output="sample.txt\n",
        )
    manifest = json.loads(entry.with_suffix(".manifest.json").read_text("utf-8"))
    effects = manifest["build"]["supported_effects"]
    for name in ("exists", "list_dir"):
        assert {"action": "read", "target_prefix": f"thirst::fs.{name}:"} in effects


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required")
def test_metadata_denial_is_terminal_on_both_hosts(tmp_path):
    write(tmp_path / "inputs" / "sample.txt", "synthetic fixture")
    entry = write(
        tmp_path / "main.thirsty",
        IMPORT
        + 'spillage { fs.list_dir("inputs") } error { pour "unexpected recovery" }\n',
    )
    policy = write(
        tmp_path / "policy.tarl",
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    launch(tmp_path, "build", entry, "--target", "js", "--policy", policy)
    for host, path in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            path,
            "--policy",
            policy,
            "--authority",
            "metadata",
            code=2,
            output="",
            error="Governance denied",
        )


@pytest.mark.parametrize("operation", ["file-exists", "list-directory"])
def test_metadata_denial_precedes_the_host_query(tmp_path, monkeypatch, operation):
    monkeypatch.chdir(tmp_path)
    policy = 'when action == "import" => ALLOW\nwhen true => DENY'

    def unexpected(*args, **kwargs):
        pytest.fail("Denied metadata reached the host adapter")

    monkeypatch.setattr(js_policy, "canonical_exists", unexpected)
    monkeypatch.setattr(js_policy, "list_canonical_directory", unexpected)
    code, data, error = request(operation, "inputs", policy)
    assert code == 2 and data == b""
    assert "Governance denied: read thirst::fs." in error


def test_node_metadata_cannot_exceed_a_declared_effect_bound(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def unexpected(*args, **kwargs):
        pytest.fail("Metadata outside the declared bound reached the host adapter")

    monkeypatch.setattr(js_policy, "list_canonical_directory", unexpected)
    code, data, error = request(
        "list-directory",
        "inputs",
        effects=[["read", "thirst::fs.list_dir:elsewhere"]],
    )
    assert code == 2 and data == b""
    assert "effect outside declared bound" in error


def test_node_metadata_keeps_the_directory_selected_before_policy(
    tmp_path, monkeypatch
):
    approved = write(tmp_path / "first" / "inputs" / "first.txt", "fixture")
    other = write(tmp_path / "other" / "inputs" / "other.txt", "fixture")
    monkeypatch.chdir(approved.parent.parent)
    require = CapabilityBroker.require

    def change_directory(broker, action, target, **context):
        result = require(broker, action, target, **context)
        if action == "read":
            monkeypatch.chdir(other.parent.parent)
        return result

    monkeypatch.setattr(CapabilityBroker, "require", change_directory)
    code, data, _ = request("list-directory", "inputs")
    assert code == 0 and json.loads(data) == ["first.txt"]


@pytest.mark.parametrize(
    ("limit", "maximum"), [("DIRECTORY_ENTRY_LIMIT", 1), ("INPUT_LIMIT", 5)]
)
def test_node_listing_returns_no_partial_result_at_limits(
    tmp_path, monkeypatch, limit, maximum
):
    write(tmp_path / "inputs" / "first.txt", "fixture")
    write(tmp_path / "inputs" / "second.txt", "fixture")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(js_input, limit, maximum)
    code, data, _ = request("list-directory", "inputs")
    assert code == GUEST_OPERATION_FAILED and data == b""


def test_node_metadata_refuses_a_link_at_an_intermediate_component(
    tmp_path, monkeypatch
):
    target = write(tmp_path / "real" / "sample.txt", "fixture")
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(target.parent, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Symbolic links are unavailable: {exc}")
    monkeypatch.chdir(tmp_path)
    code, data, _ = request("file-exists", "alias/sample.txt")
    assert code == GUEST_OPERATION_FAILED and data == b""
