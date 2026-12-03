"""Pathname semantics, policy targets, and installed reference/Node agreement."""

import json
import os
import shutil
from io import BytesIO, StringIO

import pytest

from utf.thirsty_lang import js_policy
from utf.thirsty_lang.js_path import path_arguments, path_response
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch, write

IMPORT = 'when action == "import" and target == "thirst::path" => ALLOW\n'
STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"
ABSOLUTE = "thirst::path.absolute"
RELATIVE = "thirst::path.relative"

LEXICAL = (
    ("join", ("reports", "annual.json")),
    ("join", ("folder/", "../result", "")),
    ("join", ("root", "/replacement", "a.txt")),
    ("join", (r"C:\base", r"D:\report.txt")),
    ("dirname", ("reports/annual.json",)),
    ("dirname", (r"\\server\share\report.txt",)),
    ("dirname", ("😀:report",)),
    ("basename", ("folder/",)),
    ("basename", ("reports/é.json",)),
    ("ext", ("archive.tar.gz",)),
    ("ext", (".env",)),
    ("ext", ("folder/report.",)),
)


@pytest.mark.parametrize(("name", "arguments"), LEXICAL)
def test_path_adapter_reuses_reference_lexical_semantics(name, arguments):
    operation = f"path-{name}"
    reference = STDLIB_MODULES["thirst::path"]()
    validated = path_arguments(operation, list(arguments))
    assert json.loads(path_response(operation, validated)) == reference[name](
        *arguments
    )


@pytest.mark.parametrize(
    ("operation", "value"),
    [
        ("path-join", []),
        ("path-join", ["a"] * 257),
        ("path-join", ["a" * 524_289, "x" * 524_288]),
        ("path-ext", [None]),
        ("path-ext", ["\ud800"]),
        ("path-relative", ["a", ".", "extra"]),
        ("path-absolute", "not a list"),
    ],
)
def test_path_adapter_bounds_and_validates_arguments(operation, value):
    with pytest.raises((TypeError, ValueError)):
        path_arguments(operation, value)


def exchange(op, args, policy, *, private=True, effects=None):
    request = {"op": op, "value": args, "policy": policy, "authority": "reporter"}
    if effects is not None:
        request["effects"] = effects
    stdin = BytesIO(json.dumps(request).encode("ascii"))
    stdout, stderr = BytesIO(), StringIO()
    code = js_policy._serve(stdin, stdout, stderr, private_json=private)
    return code, stdout.getvalue(), stderr.getvalue()


def read_rule(target):
    return f'when action == "read" and target == {json.dumps(target)} => ALLOW\n'


def test_private_path_reads_admit_original_first_argument_before_execution(
    monkeypatch,
):
    def forbidden(*args):
        pytest.fail("A restricted pathname reached the operating-system helper")

    monkeypatch.setattr(js_policy, "path_response", forbidden)
    policy = IMPORT + read_rule(ABSOLUTE + ":allowed") + DENY
    assert exchange("path-absolute", ["other/../allowed"], policy)[:2] == (2, b"")
    assert exchange(
        "path-absolute", ["allowed"], read_rule(ABSOLUTE + ":allowed") + DENY
    )[:2] == (2, b"")
    assert exchange("path-absolute", ["allowed"], policy, effects=[])[:2] == (2, b"")
    assert exchange("path-absolute", ["allowed"], policy, private=False)[:2] == (1, b"")
    assert exchange("path-relative", ["allowed"], policy)[:2] == (2, b"")
    assert exchange("path-absolute", ["allowed", "extra"], policy)[:2] == (
        js_policy.GUEST_OPERATION_FAILED,
        b"",
    )


def test_path_targets_include_the_bare_name_for_an_empty_first_argument(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    policy = IMPORT + read_rule(ABSOLUTE) + read_rule(RELATIVE) + DENY
    code, payload, message = exchange(
        "path-absolute", [""], policy, effects=[["read", ABSOLUTE]]
    )
    assert code == 0 and json.loads(payload) == os.path.abspath("") and message == ""
    assert exchange("path-relative", [""], policy)[:2] == (
        js_policy.GUEST_OPERATION_FAILED,
        b"",
    )
    assert exchange(
        "path-join", ["reports", "annual.json"], IMPORT + DENY, effects=[]
    ) == (
        0,
        json.dumps(os.path.join("reports", "annual.json")).encode("ascii"),
        "",
    )


def test_ordinary_lexical_paths_execute_without_a_broker_round_trip(tmp_path):
    reference = STDLIB_MODULES["thirst::path"]()
    extras = (
        "",
        ".",
        "...",
        "///",
        "/a//",
        "/a/..",
        "a/...",
        "a.é",
        "a//b/c",
        "a..",
        "../b/",
    )
    extras += ("reports/result" + "/" * 512 + "item.txt", "/" * 512 + "leaf")
    samples = list(LEXICAL)
    samples.extend(
        (name, (value,)) for name in ("dirname", "basename", "ext") for value in extras
    )
    samples.extend(
        ("join", (head, tail))
        for head in extras
        for tail in ("", ".", "leaf/", "/root")
    )
    cases = [
        (name, arguments, reference[name](*arguments)) for name, arguments in samples
    ]
    run_node_probe(
        tmp_path,
        "const pathCases = "
        + json.dumps(cases)
        + ";\n"
        + r"""
const assert = require('node:assert/strict');
__broker = () => { throw new Error('unexpected pathname broker request'); };
const operations = __pathModule();
for (const [name, args, expected] of pathCases) {
  if (process.platform === 'win32' && args.some(arg => arg.includes(':') || /^[\\/]{2}/.test(arg))) {
    continue;
  }
  assert.equal(operations.get(name)(...args), expected, [name, ...args].join(' '));
}
""",
    )


def test_installed_path_calls_and_manifest_match_the_reference(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for pathname parity")
    reference = STDLIB_MODULES["thirst::path"]()
    lexical = []
    for name, arguments in LEXICAL:
        encoded = ", ".join(
            json.dumps(argument, ensure_ascii=False) for argument in arguments
        )
        lexical.append(f"    drink v{len(lexical)} = p.{name}({encoded})\n")
    values = ", ".join(f"v{i}" for i in range(len(lexical)))
    entry = write(
        tmp_path / "pathname.thirsty",
        'import "thirst::path" as p\n'
        'import "thirst::json" as json\n'
        "glass names() effects [] {\n"
        + "".join(lexical)
        + f"    return [{values}]\n"
        + "}\n"
        'glass current() -> String effects [read "thirst::path.absolute:."] {\n'
        '    return p.absolute(".")\n'
        "}\n"
        'drink summary = [names(), current(), p.relative("reports/annual.json", "reports"),'
        ' p.relative("reports/annual.json"), p.absolute("")]\n'
        "pour json.stringify(summary)\n",
    )
    policy = write(
        tmp_path / "pathname.tarl",
        IMPORT
        + 'when action == "import" and target == "thirst::json" => ALLOW\n'
        + STDOUT
        + read_rule(ABSOLUTE + ":.")
        + read_rule(ABSOLUTE)
        + read_rule(RELATIVE + ":reports/annual.json")
        + DENY,
    )
    launch(tmp_path, "build", entry, "--policy", policy)
    manifest = json.loads(
        entry.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    effects = manifest["build"]["supported_effects"]
    for target in (ABSOLUTE, RELATIVE):
        assert {"action": "read", "target": target} in effects
        assert {"action": "read", "target_prefix": target + ":"} in effects
    assert {"action": "import", "target": "thirst::fs"} not in effects

    working = os.path.abspath(tmp_path)
    lines = [reference[name](*arguments) for name, arguments in LEXICAL]
    with_outputs = (
        json.dumps(
            [
                lines,
                working,
                "annual.json",
                os.path.join("reports", "annual.json"),
                working,
            ]
        )
        + "\n"
    )
    for host, program in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "reporter",
            output=with_outputs,
        )


@pytest.mark.parametrize("failure", ("import", "target", "bound"))
def test_installed_path_denial_blocks_new_stdout(tmp_path, failure):
    if shutil.which("node") is None:
        pytest.skip("Node is required for pathname parity")
    bound = " effects []" if failure == "bound" else ""
    entry = write(
        tmp_path / "deny-path.thirsty",
        'import "thirst::path" as p\n'
        f'glass absolute(){bound} {{ return p.absolute(".") }}\n'
        "pour absolute()\n",
    )
    target = ":other" if failure == "target" else ":."
    policy = write(
        tmp_path / "deny-path.tarl",
        ("" if failure == "import" else IMPORT)
        + STDOUT
        + read_rule(ABSOLUTE + target)
        + DENY,
    )
    launch(tmp_path, "build", entry, "--policy", policy)
    for host, program in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "reporter",
            code=2,
            output="",
            error="governance denied",
        )
