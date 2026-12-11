"""Pinned Unicode casing rules and governed host parity."""

import io
import json
import shutil

import pytest

from tests.test_portable_text import launch, write
from utf.thirsty_lang import casing_tools, js_policy
from utf.thirsty_lang._casing_data import UNICODE_VERSION
from utf.thirsty_lang.checker import Checker
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED
from utf.thirsty_lang.lexer import Lexer
from utf.thirsty_lang.parser import Parser
from utf.thirsty_lang.text_tools import MAX_TEXT_BYTES

ALLOW_IMPORT = 'when action == "import" and target == "thirst::casing" => ALLOW\n'
ALLOW_OUTPUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


@pytest.mark.parametrize(
    ("operation", "value", "locale", "expected"),
    [
        ("lower", "ΟΣ ΑΣΑ", "und", "ος ασα"),
        ("lower", "\u0345Σ Α\u0345Σ", "und", "\u0345σ α\u0345ς"),
        ("lower", "İI", "und", "i\u0307i"),
        ("upper", "Straße ﬃ", "und", "STRASSE FFI"),
        ("lower", "Iİ I\u0323\u0307 I\u0301\u0307", "tr", "ıi i\u0323 ı\u0301\u0307"),
        ("lower", "I\u034f\u0307", "tr", "ı\u034f\u0307"),
        ("upper", "iı", "AZ", "İI"),
        ("lower", "İI", "az", "iı"),
        (
            "lower",
            "I\u0323\u0301 J\u0300 Į\u0303",
            "lt",
            "i\u0307\u0323\u0301 j\u0307\u0300 į\u0307\u0303",
        ),
        ("lower", "ÌÍĨ", "lt", "i\u0307\u0300i\u0307\u0301i\u0307\u0303"),
        ("lower", "I\u0323", "lt", "i\u0323"),
        (
            "upper",
            "i\u0323\u0307 i\u0301\u0307 \U0001d422\u0307",
            "lt",
            "I\u0323 I\u0301\u0307 \U0001d422",
        ),
        ("lower", "\U00016ea0", "und", "\U00016ebb"),
    ],
)
def test_unicode_casing_contexts(operation, value, locale, expected):
    assert getattr(casing_tools, operation)(value, locale) == expected


def test_casing_validation_and_expanding_output_limit():
    assert casing_tools.upper("", "lt") == ""
    for operation in (casing_tools.lower, casing_tools.upper):
        with pytest.raises(TypeError, match="Expected a String"):
            operation([], "und")
        with pytest.raises(TypeError, match="locale profile"):
            operation("x", 1)
        for locale in ("", "en", "tr-TR", "ＴＲ", "und" * 40):
            with pytest.raises(ValueError, match="locale profile"):
                operation("", locale)
        with pytest.raises(ValueError, match="invalid Unicode scalar"):
            operation("\ud800", "und")
        with pytest.raises(ValueError, match="UTF-8 byte limit"):
            operation("a" * (MAX_TEXT_BYTES + 1), "und")
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        casing_tools.lower("İ" * (MAX_TEXT_BYTES // 2), "und")


def test_casing_private_protocol_checks_binding_and_version():
    request = {
        "op": "casing-lower",
        "authority": "reader",
        "policy": ALLOW_IMPORT + DENY,
        "value": "İ",
        "locale": "tr",
        "casing_version": UNICODE_VERSION,
        "effects": [],
    }

    def exchange(envelope):
        output, error = io.BytesIO(), io.StringIO()
        code = js_policy._serve(
            io.BytesIO(json.dumps(envelope).encode()), output, error, private_json=True
        )
        return code, output.getvalue(), error.getvalue()

    assert exchange(request) == (0, b'"i"', "")
    status, output, error = exchange({**request, "casing_version": "1.0.0"})
    assert (status, output) == (1, b"")
    assert "Incompatible Unicode casing data version" in error
    status, output, error = exchange({**request, "policy": DENY})
    assert (status, output) == (2, b"")
    assert "thirst::casing" in error
    assert exchange({**request, "locale": "unknown"})[:2] == (
        GUEST_OPERATION_FAILED,
        b"",
    )


def test_casing_namespace_governance_and_host_parity(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for portable casing conformance")
    source = write(
        tmp_path / "entry.thirsty",
        'import "thirst::casing" as casing\n'
        "glass label(value: String) -> String effects [] {\n"
        '    return casing.lower(value, "tr")\n'
        "}\n"
        'pour label("Iİ")\n'
        'pour casing.upper("Straße", "und")\n'
        'pour casing.lower("Ì", "lt")\n'
        'spillage { casing.lower("x", "en") }\n'
        'error { pour "invalid locale" }\n',
    )
    for allowed in (True, False):
        policy = write(
            tmp_path / "policy.tarl",
            (ALLOW_IMPORT if allowed else "") + ALLOW_OUTPUT + DENY,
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
                code=0 if allowed else 2,
                output=(
                    "ıi\nSTRASSE\ni\u0307\u0300\ninvalid locale\n" if allowed else ""
                ),
                error=None if allowed else "thirst::casing",
            )


def test_casing_charges_execution_work(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for portable casing conformance")
    source = write(
        tmp_path / "bounded.thirsty",
        'import "thirst::casing" as c\n' + f'pour c.lower("{"A" * 16_384}", "und")\n',
    )
    policy = write(tmp_path / "policy.tarl", ALLOW_IMPORT + ALLOW_OUTPUT + DENY)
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


def test_checker_knows_casing_parameter_and_return_types():
    source = (
        'import "thirst::casing" as c\n'
        'drink wrong_locale = c.lower("example", 1)\n'
        'drink wrong_result: Int = c.upper("example", "und")\n'
    )
    program = Parser(Lexer(source).lex()).parse()
    assert [item.code for item in Checker().check_all(program)] == ["E021", "E021"]
