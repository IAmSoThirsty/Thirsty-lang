"""Strict scalar escapes must preserve source positions and governed behavior."""

import json
import re
from pathlib import Path

import pytest

from utf.thirsty_lang.formatter import FormatSafetyError, format_source
from utf.thirsty_lang.frontend import parse_source
from utf.thirsty_lang.lexer import Lexer, SourceLayout
from utf.thirsty_lang.lsp_source import analyze_document
from utf.thirsty_lang.parser import Parser
from utf.thirsty_lang.source_limits import MAX_FRONTEND_DIAGNOSTICS
from utf.thirsty_lang.token import TokenType

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write

ROOT = Path(__file__).resolve().parents[1]
ALLOW = 'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n'


@pytest.mark.parametrize("quote", ["'", '"'])
def test_scalar_range_and_spans(quote):
    raw = r"\u{0}\u{000041}\u{d7ff}\u{E000}\u{10ffff}\u{1f4a7}"
    literal = "@" + quote + raw + quote
    layout = SourceLayout()
    program, errors, _, tokens = parse_source(literal, layout=layout)
    assert not errors
    assert tokens[0].type == TokenType.STRING
    assert tokens[0].lexeme == "\0A\ud7ff\ue000\U0010ffff💧"
    assert layout.token_offsets[0] == (0, len(literal))
    assert program.stmts[0].expr.span == (1, 1, 1, len(literal) + 1)


def test_multiline_and_legacy_string_locations():
    program, errors, _, tokens = parse_source('@"a\nb" "c\\nd"')
    assert not errors
    assert [s.expr.span for s in program.stmts] == [(1, 1, 2, 3), (2, 4, 2, 10)]
    assert [t.lexeme for t in tokens[:-1]] == ["a\nb", "c\nd"]


def test_simple_escapes_and_backslash_are_decoded_just_once():
    source = r"""@"\0\n\r\t\'\"\\\u{5C}u{41}" """
    _, errors, _, tokens = parse_source(source)
    assert not errors
    assert tokens[0].lexeme == "\0\n\r\t'\"\\\\u{41}"


@pytest.mark.parametrize(
    "escape",
    [
        r"\u",
        r"\u41",
        r"\u{}",
        r"\u{41",
        r"\u{-1}",
        r"\u{A_1}",
        r"\u{٢}",
        r"\u{0x41}",
        r"\u{0000041}",
        r"\u{110000}",
        r"\u{FFFFff}",
        r"\u{D800}",
        r"\u{00dFff}",
        r"\x41",
        r"\q",
        "\\\n",
    ],
)
def test_malformed_escape_is_terminal_and_cannot_hide_a_statement(escape):
    source = (
        'module demo: governed\npour "before"\npour @"' + escape + '"\npour "after"'
    )
    program, errors, _, tokens = parse_source(source)
    assert program.parse_failed and not program.stmts
    assert [error.code for error in errors] == ["E004"]
    assert errors[0].span[:2] == (3, 8)
    assert tokens[-2].lexeme == "after"
    assert Parser(list(tokens)).parse().parse_failed
    with pytest.raises(FormatSafetyError, match="E004"):
        format_source(source)


def test_strict_errors_respect_frontend_bounds_and_eof():
    lexer = Lexer('@"' + r"\q" * (MAX_FRONTEND_DIAGNOSTICS + 1) + '"')
    assert [t.type for t in lexer.lex()] == [TokenType.EOF]
    assert [d.code for d in lexer.errors] == ["E902"]
    for source, code in [
        ('@ "ok"', "E001"),
        ('@"abc\\', "E002"),
        ("@'unfinished", "E002"),
    ]:
        assert parse_source(source)[1][0].code == code


def test_editor_points_to_the_escape_in_utf16():
    diagnostics, symbols = analyze_document('pour @"💧\\u{D800}"')
    assert not symbols and len(diagnostics) == 1
    assert diagnostics[0]["code"] == "E004"
    assert diagnostics[0]["range"] == {
        "start": {"line": 0, "character": 9},
        "end": {"line": 0, "character": 17},
    }


def test_editor_escape_scopes_match_scalar_bounds():
    grammar = ROOT / "vscode-extension/syntaxes/thirsty.tmLanguage.json"
    repo = json.loads(grammar.read_text(encoding="utf8"))["repository"]
    strict = repo["strings"]["patterns"][:2]
    assert [rule["begin"] for rule in strict] == ['@"', "@'"]
    assert all(rule["patterns"] == [{"include": "#scalar-escapes"}] for rule in strict)
    matcher = re.compile(repo["scalar-escapes"]["patterns"][0]["match"])
    for spelling in [
        "0",
        "F",
        "fff",
        "d7ff",
        "D800",
        "0DA00",
        "00Dfff",
        "e000",
        "10ffff",
        "110000",
        "0000000",
        "1F4A7",
        "０",
    ]:
        raw = "\\u{" + spelling + "}"
        assert bool(matcher.fullmatch(raw)) == (not parse_source('@"' + raw + '"')[1])


def test_formatter_retains_contract_target_import_and_comment_meaning():
    source = r"""import @"a\u{27}b\\c" as local
// Keep this escape verbatim: \u{41}
glass publish(s) effects [write @"std\u{6F}ut"] requires s == @"\u{1f4a7}" {
    pour @"\u{0}\r\u{200D}\t"
}
"""
    rendered = format_source(source)
    assert format_source(rendered) == rendered
    assert r"// Keep this escape verbatim: \u{41}" in rendered
    assert "\r" not in rendered and "\0" not in rendered
    program, errors, _, _ = parse_source(rendered)
    assert not errors and program.stmts[0].module_path == "a'b\\c"
    assert program.stmts[1].effects == (("write", "stdout"),)


def test_legacy_escapes_and_identifier_adjacency_on_both_hosts(tmp_path):
    source = r"""drink u = "ok"
pour u"\u{41}"
pour "\u{41}\q\r"
"""
    run_both(
        tmp_path, *compile_program(tmp_path, source, ALLOW), output="ok\nu{41}qr\n"
    )


def test_scalar_target_is_exact_and_never_grants_authority(tmp_path):
    source = r"""glass publish(s: String) effects [write @"std\u{6F}ut"] requires s == "💧" {
    pour s
}
publish(@'\u{1F4A7}')
pour length(@"e\u{301}")
pour length(@"\u{E9}")
"""
    allow_call = 'when action == "publish" => ALLOW\n'
    allow_output = (
        'when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW\n'
    )
    src, js, policy = compile_program(
        tmp_path, source, allow_call + allow_output + "when true => DENY\n"
    )
    manifest = json.loads(src.with_suffix(".manifest.json").read_text("utf8"))
    assert manifest["functions"][0]["effect_bound"] == [
        {"action": "write", "target": "stdout"}
    ]
    run_both(tmp_path, src, js, policy, output="💧\n2\n1\n")
    src, js, policy = compile_program(
        tmp_path, source, allow_call + "when true => DENY\n"
    )
    run_both(tmp_path, src, js, policy, code=2, output="", error="governance denied")


def test_bad_scalar_prevents_output_and_build(tmp_path):
    source = write(tmp_path / "invalid.thirsty", 'pour "before"\npour @"\\u{d800}"\n')
    policy = write(tmp_path / "stdout.tarl", ALLOW)
    for mode in ("run", "build"):
        result = launch(
            tmp_path, mode, source, "--policy", policy, code=1, output="", error="E004"
        )
        assert result.stderr.count("E004") == 1
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".manifest.json").exists()
