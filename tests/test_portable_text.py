"""Text values agree across hosts, including resource and import boundaries."""

import json
import shutil
from io import BytesIO, StringIO

import pytest

from utf.thirsty_lang import js_policy, text_tools

from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch, write

CASES = (
    ("split", ("🙂|🧪||", "|"), ["🙂", "🧪", "", ""]),
    ("split", ("::🙂::", "::", 1), ["", "🙂::"]),
    ("split", ("a:b", ":", 0), ["a:b"]),
    ("split", ("", "💧"), [""]),
    ("join", (["a", "", "🙂"], "φ"), "aφφ🙂"),
    ("join", ([], "x"), ""),
    ("replace", ("banana", "ana", "$&", 1), "b$&na"),
    ("replace", ("🧪x🧪", "🧪", "β"), "βxβ"),
    ("replace", ("🧪x🧪", "🧪", "", 0), "🧪x🧪"),
    ("replace", ("aaaaa", "aa", ""), "a"),
    ("find", ("🙂🙃e\u0301🌊", "🌊"), 4),
    ("find", ("🙂é", "e\u0301"), -1),
    ("find", ("🙂", ""), 0),
    ("starts_with", ("💧é", "💧"), True),
    ("ends_with", ("💧é", "é"), True),
    ("ends_with", ("a\n", "a"), False),
    ("trim", ("\u0085\u00a0🙂 \u2009\u202f",), "🙂"),
    ("trim", ("\u3000\u2028\u2029",), ""),
    ("trim", ("\u3000\ufeffa\x1c ",), "\ufeffa\x1c"),
)

INVALID = (
    ("split", ("a", "")),
    ("split", ("a:b", ":", -1)),
    ("split", ("a:b", ":", False)),
    ("replace", ("aa", "", "x")),
    ("replace", ("aaa", "a", "b", 1048577)),
    ("replace", ("x", "x", 3)),
    ("starts_with", ("a", 1)),
    ("ends_with", (None, "x")),
    ("join", (["a", 3], ",")),
    ("join", ("a", ",")),
    ("find", ("a", "\ud800")),
    ("trim", ("\udfff",)),
)


def test_literal_operations_match_on_both_hosts(tmp_path):
    for method, args, expected in CASES:
        assert getattr(text_tools, method)(*args) == expected
    for method, args in INVALID:
        with pytest.raises((TypeError, ValueError)):
            getattr(text_tools, method)(*args)
    run_node_probe(
        tmp_path,
        "const cases = " + json.dumps(CASES) + ";\n"
        "const invalid = "
        + json.dumps(INVALID)
        + ";\n"
        + r"""
const assert = require('node:assert/strict');
const text = __textModule();
const convert = value => typeof value === 'number' ? BigInt(value) : value;
for (const [name, args, expected] of cases) {
  assert.deepEqual(text.get(name)(...args.map(convert)), convert(expected), name);
}
for (const [name, args] of invalid) {
  assert.throws(() => text.get(name)(...args.map(convert)), undefined, name);
}
""",
    )


def test_exact_byte_and_part_boundaries(tmp_path):
    assert text_tools.ends_with("🙂" * 262144, "🙂")
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        text_tools.ends_with("🙂" * 262145, "🙂")
    assert len(text_tools.split(":" * 65535, ":")) == 65536
    with pytest.raises(ValueError, match="part limit"):
        text_tools.split(":" * 65536, ":")
    assert text_tools.split(":" * 65536, ":", 1) == ["", ":" * 65535]
    with pytest.raises(ValueError, match="part limit"):
        text_tools.join([""] * 65537, "")
    assert text_tools.replace("x" * 256, "x", "🙂" * 1024) == "🙂" * 262144
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        text_tools.replace("x" * 257, "x", "🙂" * 1024)
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        text_tools.join([""] * 1026, "🙂" * 256)
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        text_tools.join(["🙂" * 262144, "z"], "")
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const text = __textModule();
const split = text.get('split'), join = text.get('join'), replace = text.get('replace');
assert.equal(text.get('ends_with')('🙂'.repeat(262144), '🙂'), true);
assert.throws(() => text.get('ends_with')('🙂'.repeat(262145), '🙂'), /UTF-8 byte limit/);
assert.equal(split(':'.repeat(65535), ':').length, 65536);
assert.throws(() => split(':'.repeat(65536), ':'), /part limit/);
assert.deepEqual(split(':'.repeat(65536), ':', 1n), ['', ':'.repeat(65535)]);
assert.throws(() => join(Array(65537).fill(''), ''), /part limit/);
assert.equal(replace('x'.repeat(256), 'x', '🙂'.repeat(1024)), '🙂'.repeat(262144));
assert.throws(() => replace('x'.repeat(257), 'x', '🙂'.repeat(1024)), /UTF-8 byte limit/);
assert.throws(() => join(Array(1026).fill(''), '🙂'.repeat(256)), /UTF-8 byte limit/);
assert.throws(() => join(['🙂'.repeat(262144), 'z'], ''), /UTF-8 byte limit/);
""",
    )


def test_node_text_work_uses_the_host_step_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", "4")
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
assert.throws(
  () => __textModule().get('trim')('x'.repeat(1024) + 'y'),
  error => __isTerminal(error) && error.executionStop && /step limit exceeded at text input/.test(error.message),
);
""",
    )


def test_compiled_text_operations_and_import_policy(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for cross-host text verification")
    source = write(
        tmp_path / "sanitize.thirsty",
        'import "thirst::text" as t\n'
        "glass format(value: String) -> String effects [] {\n"
        '    drink parts: Reservoir[String] = t.split(t.trim(value), "|")\n'
        '    return t.join(parts, "::")\n'
        "}\n"
        'pour format("　alpha|🙂|β　")\n'
        'pour t.find("🙂β", "β")\n',
    )
    allow_write = 'when action == "write" and target == "stdout" => ALLOW\n'
    contract = 'when action == "import" and target == "thirst::text" => ALLOW\n'
    policy = write(
        tmp_path / "policy.tarl", contract + allow_write + "when true => DENY\n"
    )
    for admitted in (True, False):
        if not admitted:
            policy.write_text(allow_write + "when true => DENY\n", encoding="utf-8")
        launch(tmp_path, "build", source, "--policy", policy)
        for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
            launch(
                tmp_path,
                host,
                entry,
                "--policy",
                policy,
                "--authority",
                "reporter",
                output="alpha::🙂::β\n1\n" if admitted else "",
                code=0 if admitted else 2,
                error=None if admitted else "thirst::text",
            )


NORMALIZATION_CASES = (
    (("e\u0301",), "\u00e9"),
    (("\u00e9", "NFD"), "e\u0301"),
    (("\u212b\ufb03\uff21", "NFKC"), "\u00c5ffiA"),
    (("\u212b\ufb03\uff21", "NFKD"), "A\u030affiA"),
    (("\uac01", "NFD"), "\u1100\u1161\u11a8"),
    (("\u1100\u1161\u11a8", "NFC"), "\uac01"),
    (("\U0001f30a\u0315\u0300", "NFD"), "\U0001f30a\u0300\u0315"),
)


@pytest.mark.parametrize(("args", "expected"), NORMALIZATION_CASES)
def test_normalization_values(args, expected):
    assert text_tools.normalize(*args) == expected
    assert (
        text_tools.normalize(expected, args[1] if len(args) == 2 else "NFC") == expected
    )


def test_normalization_checks_decomposed_runs_and_result_size():
    text_tools.normalize("\u0344" * 15, "NFD")
    with pytest.raises(ValueError, match="nonstarter limit"):
        text_tools.normalize("\u0344" * 16, "NFD")
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        text_tools.normalize("\ufdfa" * 40_000, "NFKD")
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        text_tools.normalize("x" * (text_tools.MAX_TEXT_BYTES + 1))
    with pytest.raises(ValueError, match="invalid Unicode scalar"):
        text_tools.normalize("\ud800")
    with pytest.raises(ValueError, match="normalization form"):
        text_tools.normalize("data", "nfc")


def test_normalization_private_dispatch_checks_import_and_form():
    request = {
        "op": "normalize-text",
        "authority": "reporter",
        "policy": 'when action == "import" and target == "thirst::text" => ALLOW\n',
        "value": "e\u0301",
        "form": "NFC",
        "effects": [],
    }

    def serve(**fields):
        source = BytesIO(json.dumps({**request, **fields}).encode("ascii"))
        result, error = BytesIO(), StringIO()
        status = js_policy._serve(source, result, error, private_json=True)
        return status, result.getvalue(), error.getvalue()

    assert serve() == (0, b'"\\u00e9"', "")
    status, result, error = serve(form="wrong")
    assert (status, result) == (js_policy.GUEST_OPERATION_FAILED, b"")
    assert "normalization form" in error
    status, result, error = serve(policy="when true => DENY\n")
    assert (status, result) == (2, b"")
    assert "import thirst::text" in error


def test_compiled_normalization_matches_reference_and_respects_policy(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for cross-host normalization verification")
    source = write(
        tmp_path / "normalize.thirsty",
        'import "thirst::text" as t\n'
        "glass normalized(value: String, form: String) -> String effects [] {\n"
        "    return t.normalize(value, form)\n"
        "}\n"
        + "".join(
            f"pour normalized({json.dumps(args[0], ensure_ascii=False)}, "
            f"{json.dumps(args[1] if len(args) == 2 else 'NFC')})\n"
            for args, _ in NORMALIZATION_CASES
        )
        + 'pour t.normalize("e\u0301")\n'
        + 'pour t.find("\u00e9", "e\u0301")\n',
    )
    expected = (
        "".join(result + "\n" for _, result in NORMALIZATION_CASES) + "\u00e9\n-1\n"
    )
    allow_write = 'when action == "write" and target == "stdout" => ALLOW\n'
    allow_import = 'when action == "import" and target == "thirst::text" => ALLOW\n'
    for admitted in (True, False):
        policy = write(
            tmp_path / "normalize.tarl",
            (allow_import if admitted else "") + allow_write + "when true => DENY\n",
        )
        launch(tmp_path, "build", source, "--policy", policy)
        for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
            launch(
                tmp_path,
                host,
                entry,
                "--policy",
                policy,
                "--authority",
                "reporter",
                code=0 if admitted else 2,
                output=expected if admitted else "",
                error=None if admitted else "thirst::text",
            )
