"""Pinned Unicode conformance and installed host parity for grapheme operations."""

import io
import json
import shutil
from pathlib import Path

import pytest

from tests.test_portable_text import launch, write
from utf.thirsty_lang import grapheme_tools, js_policy
from utf.thirsty_lang._grapheme_data import UNICODE_VERSION
from utf.thirsty_lang.checker import Checker
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED
from utf.thirsty_lang.lexer import Lexer
from utf.thirsty_lang.parser import Parser
from utf.thirsty_lang.text_tools import MAX_PARTS, MAX_TEXT_BYTES

DATA = Path(__file__).parent / "fixtures/unicode/GraphemeBreakTest-17.0.0.txt"
WRITE = 'when action == "write" and target == "stdout" => ALLOW\n'
IMPORT = 'when action == "import" and target == "thirst::grapheme" => ALLOW\n'


def test_unicode_grapheme_break_conformance():
    tested = 0
    for line, content in enumerate(DATA.read_text(encoding="utf-8").splitlines(), 1):
        tokens = content.partition("#")[0].split()
        if not tokens:
            continue
        assert tokens[0] == tokens[-1] == "÷"
        expected: list[str] = []
        for marker, scalar in zip(tokens[:-1:2], tokens[1::2], strict=True):
            if marker == "÷":
                expected.append("")
            else:
                assert marker == "×"
            expected[-1] += chr(int(scalar, 16))
        value = "".join(expected)
        assert grapheme_tools.split(value) == expected, (line, tokens)
        assert grapheme_tools.count(value) == len(expected), (line, tokens)
        for i, cluster in enumerate(expected):
            assert grapheme_tools.slice_text(value, i, i + 1) == cluster, (line, i)
            assert grapheme_tools.slice_text(value, i - len(expected), i + 1) == cluster
            first, last = grapheme_tools.slice_offsets(value, i, i + 1)
            encoded = value.encode("utf-16-le")
            assert encoded[first * 2 : last * 2].decode("utf-16-le") == cluster
        tested += 1
    assert tested == 766


def test_grapheme_limits_and_input_validation():
    assert grapheme_tools.split("") == []
    assert grapheme_tools.count("") == 0
    assert grapheme_tools.count("A" * (MAX_PARTS + 1)) == MAX_PARTS + 1
    with pytest.raises(ValueError, match="grapheme part limit"):
        grapheme_tools.split("A" * (MAX_PARTS + 1))
    for operation in (grapheme_tools.count, grapheme_tools.split):
        with pytest.raises(ValueError, match="UTF-8 byte limit"):
            operation("🙂" * (MAX_TEXT_BYTES // 4 + 1))
        with pytest.raises(ValueError, match="invalid Unicode scalar"):
            operation("\udbff")
        with pytest.raises(TypeError, match="Expected a String"):
            operation(["a"])
    assert grapheme_tools.split("a" + "\u0308" * 70_000) == ["a" + "\u0308" * 70_000]


def test_private_grapheme_operation_requires_the_pinned_version_and_import():
    request = {
        "op": "grapheme-count",
        "authority": "reader",
        "policy": IMPORT + "when true => DENY",
        "value": "e\u0301",
        "grapheme_version": UNICODE_VERSION,
        "effects": [],
    }

    def exchange(envelope):
        response = io.BytesIO()
        errors = io.StringIO()
        status = js_policy._serve(
            io.BytesIO(json.dumps(envelope).encode()),
            response,
            errors,
            private_json=True,
        )
        return status, response.getvalue(), errors.getvalue()

    assert exchange(request) == (0, b"1", "")
    status, data, error = exchange({**request, "grapheme_version": "99.0.0"})
    assert (status, data) == (1, b"")
    assert "Incompatible Unicode grapheme data version" in error
    status, data, error = exchange({**request, "policy": "when true => DENY"})
    assert (status, data) == (2, b"")
    assert "thirst::grapheme" in error
    status, data, error = exchange({**request, "value": "\ud800"})
    assert (status, data) == (GUEST_OPERATION_FAILED, b"")
    assert "invalid Unicode scalar" in error


def test_grapheme_namespace_on_both_installed_hosts(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for portable grapheme conformance")
    text = "e\u0301👩‍👩‍👧‍👦🇺🇸क्ष"
    source = write(
        tmp_path / "report.thirsty",
        'import "thirst::grapheme" as g\n'
        "glass groups(value: String) -> Reservoir[String] effects [] {\n"
        "    return g.split(value)\n"
        "}\n"
        f"drink input = {json.dumps(text, ensure_ascii=False)}\n"
        "pour g.count(input)\n"
        "refill (part in groups(input)) {\n"
        "    pour part\n"
        "}\n",
    )
    expected = "4\ne\u0301\n👩‍👩‍👧‍👦\n🇺🇸\nक्ष\n"
    for admitted in (True, False):
        policy = write(
            tmp_path / "report.tarl",
            (IMPORT if admitted else "") + WRITE + "when true => DENY\n",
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
                "reader",
                code=0 if admitted else 2,
                output=expected if admitted else "",
                error=None if admitted else "thirst::grapheme",
            )


def test_grapheme_work_is_metered_on_both_hosts(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for portable grapheme conformance")
    source = write(
        tmp_path / "bounded.thirsty",
        'import "thirst::grapheme" as g\n' f'pour g.count("{"a" * 16_384}")\n',
    )
    policy = write(tmp_path / "bounded.tarl", IMPORT + WRITE + "when true => DENY")
    launch(tmp_path, "build", source, "--policy", policy)
    for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "reader",
            "--max-steps",
            "20",
            code=1,
            output="",
            error="step limit exceeded",
        )


def test_checker_knows_grapheme_input_and_result_types():
    source = (
        'import "thirst::grapheme" as g\n'
        "drink bad = g.count(42)\n"
        'drink also_bad: Int = g.split("abc")\n'
    )
    ast = Parser(Lexer(source).lex()).parse()
    assert [item.code for item in Checker().check_all(ast)] == ["E021", "E021"]
