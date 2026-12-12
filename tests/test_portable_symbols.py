"""Checked symbol declarations bind immutable source names on both hosts."""

import pytest

from utf.thirsty_lang import cli
from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.typesys import StringType
from utf.thirsty_lang.write_instructions import DeclareSymbol, DeclareVariable

from .test_function_effect_bounds import compile_program, run_both


def test_symbol_is_a_checked_string_declaration_and_formats_as_source():
    program, errors, _ = cli._parse_source("symbol Ready;\ndrink state: String = Ready")
    assert not errors
    checked = check_module_ir(program)
    symbol, variable = program.stmts
    record = checked.write_instruction(symbol, DeclareSymbol)
    assert record.name == "Ready"
    assert isinstance(record.binding_type, StringType)
    assert checked.exports.exports["Ready"] == record.binding_type
    with pytest.raises(ValueError, match="Missing checked DeclareSymbol"):
        checked.write_instruction(variable, DeclareSymbol)
    with pytest.raises(ValueError, match="Missing checked DeclareVariable"):
        checked.write_instruction(symbol, DeclareVariable)
    formatted = format_program(program)
    parsed, errors, _ = cli._parse_source(formatted)
    assert not errors
    assert (
        check_module_ir(parsed).write_instruction(parsed.stmts[0], DeclareSymbol)
        == record
    )
    with pytest.raises(ValueError, match="does not support SymbolStmt"):
        cli._transpile_to_js(program)


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ('Ready = "new"', "E020"),
        ("symbol Ready", "E010"),
        ("drink Ready = 4", "E010"),
        ("drink state: Int = Ready", "E021"),
    ],
)
def test_symbol_write_and_type_errors(extra, code):
    _, errors, _ = cli._check_source("symbol Ready\n" + extra)
    assert [error.code for error in errors] == [code]


def test_symbols_preserve_scope_spelling_and_void_completion(tmp_path):
    source = """symbol Ready;
symbol Ω
symbol __proto__
drink label = "outer"
drink status: String = Ready
thirsty (true) {
    pour label
    symbol label
    pour label
}
glass local() -> String {
    symbol Inner
    return Inner
}
drink finish = glass() { 42; symbol Last }
pour status
pour Ω
pour __proto__
pour label
pour local()
pour finish()
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="outer\nlabel\nReady\nΩ\n__proto__\nouter\nInner\nNone\n",
    )


def test_exported_symbol_is_a_string_on_both_hosts(tmp_path):
    (tmp_path / "states.thirsty").write_text(
        "symbol Pending\nsymbol Released\n", encoding="utf-8"
    )
    source = """import "states.thirsty" as states
drink state: String = states.Pending
pour state
pour states.Released
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="Pending\nReleased\n")


def test_exported_symbol_still_requires_import_permission(tmp_path):
    module = tmp_path / "states.thirsty"
    module.write_text("symbol Trusted\n", encoding="utf-8")
    source = 'import "states.thirsty" as states\npour states.Trusted\n'
    policy = 'when action == "import" => DENY\nwhen true => ALLOW\n'
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy),
        output="",
        code=2,
        error=str(module.resolve()),
    )


def test_symbol_spelling_grants_no_output_authority(tmp_path):
    run_both(
        tmp_path,
        *compile_program(tmp_path, "symbol ALLOW\npour ALLOW\n", "when true => DENY\n"),
        output="",
        code=2,
        error="governance denied",
    )
