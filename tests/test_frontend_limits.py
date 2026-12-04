"""Bound source acquisition and analysis before either governed host runs."""

import shutil
from argparse import Namespace
from io import BytesIO

import pytest

from utf.thirsty_lang import cli, source_limits
from utf.thirsty_lang.ast import ExprStmt, IntLiteral, Program
from utf.thirsty_lang.checker import check_ast
from utf.thirsty_lang.lexer import Lexer
from utf.thirsty_lang.package_manager import PackageManager
from utf.thirsty_lang.parser import Parser
from utf.thirsty_lang.source_limits import (
    MAX_FRONTEND_DIAGNOSTICS,
    MAX_SOURCE_BYTES,
    MAX_SOURCE_TOKENS,
    MAX_SYNTAX_DEPTH,
    SourceLimitError,
    read_source_stream,
)
from utf.thirsty_lang.token import TokenType

from .test_js_source_modules import launch, write

POLICY = "when true => ALLOW\n"
SPAN = (1, 1, 1, 2)


def scan(source):
    lexer = Lexer(source)
    tokens = lexer.lex()
    return lexer, tokens


def parse(source):
    lexer, tokens = scan(source)
    parser = Parser(tokens)
    tree = parser.parse()
    return lexer, parser, tree


def test_source_stream_requests_at_most_one_witness_byte():
    class ObservedStream(BytesIO):
        def read(self, size=-1):
            assert size == MAX_SOURCE_BYTES + 1
            return super().read(size)

    exact = b"x" * MAX_SOURCE_BYTES
    assert read_source_stream(ObservedStream(exact)) == exact
    stream = ObservedStream(exact + b"extra")
    with pytest.raises(SourceLimitError, match="byte UTF-8 limit"):
        read_source_stream(stream)
    assert stream.tell() == MAX_SOURCE_BYTES + 1


def test_lexing_checks_encoded_bytes_and_preserves_limit_diagnostic():
    text = "é" * (MAX_SOURCE_BYTES // 2)
    lexer, tokens = scan("//" + text[:-1])
    assert not lexer.errors
    assert [item.type for item in tokens] == [TokenType.EOF]
    lexer, parser, tree = parse("//" + text)
    assert tree.parse_failed and not tree.stmts
    assert lexer.errors == parser.errors
    (failure,) = parser.errors
    assert failure.code == "E902" and "byte UTF-8 limit" in failure.message


def test_token_limit_includes_separators_and_leaves_no_executable_prefix():
    lexer, tokens = scan(";" * MAX_SOURCE_TOKENS)
    assert len(tokens) == MAX_SOURCE_TOKENS + 1 and not lexer.errors
    lexer, parser, tree = parse('pour "prefix"\n' + ";" * MAX_SOURCE_TOKENS)
    assert tree.parse_failed and not tree.stmts
    (failure,) = lexer.errors
    assert failure.code == "E902" and "tokens" in failure.message
    assert parser.errors == lexer.errors


@pytest.mark.parametrize(
    ("source", "detail"),
    [
        ("(" * MAX_SYNTAX_DEPTH + "1" + ")" * MAX_SYNTAX_DEPTH, "syntax exceeds"),
        ("not " * MAX_SYNTAX_DEPTH + "true", "syntax exceeds"),
        (
            "drink items: "
            + "Reservoir[" * MAX_SYNTAX_DEPTH
            + "Int"
            + "]" * MAX_SYNTAX_DEPTH,
            "syntax exceeds",
        ),
        ("thirsty (true) {} hydrated " * MAX_SYNTAX_DEPTH + "{}", "syntax exceeds"),
        ("1" + " + 1" * 100, "AST nesting exceeds"),
        ("table" + ".item" * 100, "AST nesting exceeds"),
    ],
)
def test_recursive_syntax_and_flat_ast_chains_stop_without_recovery(source, detail):
    lexer, parser, tree = parse('pour "prefix"\n' + source)
    assert not lexer.errors and tree.parse_failed and not tree.stmts
    (failure,) = parser.errors
    assert failure.code == "E902" and detail in failure.message


def test_each_analysis_pass_has_a_diagnostic_ceiling():
    count = MAX_FRONTEND_DIAGNOSTICS + 1
    lexer, tokens = scan("@" * count)
    assert len(tokens) == 1
    assert [item.code for item in lexer.errors] == ["E902"]
    lexer, parser, tree = parse("pour )\n" * count)
    assert not lexer.errors
    assert [item.code for item in parser.errors] == ["E902"]
    assert tree.parse_failed and not tree.stmts
    _, parser, tree = parse("pour unknown_name\n" * count)
    assert not parser.errors
    assert [item.code for item in check_ast(tree)] == ["E902"]


def test_checker_caps_accumulated_statements_before_semantic_analysis(monkeypatch):
    monkeypatch.setattr(source_limits, "MAX_AST_NODES", 8)
    statement = ExprStmt(span=SPAN, expr=IntLiteral(span=SPAN, value=7))
    assert not check_ast(Program(stmts=[statement] * 3))
    (failure,) = check_ast(Program(stmts=[statement] * 4))
    assert failure.code == "E902" and "AST exceeds 8 nodes" in failure.message


def test_repl_rejects_over_budget_history_and_clear_allows_new_work(
    monkeypatch, capsys
):
    monkeypatch.setattr(source_limits, "MAX_AST_NODES", 5)
    lines = iter(["pour 101", "pour 202", "pour 303", ".clear", "pour 404", "exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(lines))
    cli.cmd_repl(Namespace(trace=False, opt=0, thirst_level=None, unsafe_core=True))
    output = capsys.readouterr().out.splitlines()
    assert all(output.count(str(value)) == 1 for value in (101, 202, 404))
    assert "303" not in output
    assert any("E902" in line for line in output)


def test_frontend_limits_preserve_valid_nearby_syntax():
    _, parser, tree = parse("pour " + "(" * 24 + "1" + ")" * 24 + " + 1" * 15)
    assert not parser.errors and not tree.parse_failed and not check_ast(tree)


@pytest.mark.parametrize("command", ["run", "build", "fmt", "prove"])
def test_entry_points_reject_oversized_raw_files_before_writing(tmp_path, command):
    entry = tmp_path / "main.thirsty"
    # A normalized CRLF document would fit. Bytes on disk determine admission.
    oversized = b"// hi\r\n" * (MAX_SOURCE_BYTES // 7 + 1)
    entry.write_bytes(oversized)
    policy = write(tmp_path / "gate.tarl", POLICY)
    artifact = tmp_path / "main.js"
    artifact.write_bytes(b"previous artifact")
    flags = ("--policy", policy) if command != "fmt" else ()
    launch(tmp_path, command, entry, *flags, code=1, error="byte UTF-8 limit")
    assert entry.read_bytes() == oversized
    assert artifact.read_bytes() == b"previous artifact"
    assert not entry.with_suffix(".manifest.json").exists()


def test_node_rechecks_frontend_limits_before_starting_a_verified_artifact(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node required for verified artifact launch")
    main = write(tmp_path / "main.thirsty", 'pour "old"\n')
    policy = write(tmp_path / "gate.tarl", POLICY)
    launch(tmp_path, "build", main, "--policy", policy)
    artifact = main.with_suffix(".js")
    saved = artifact.read_bytes()
    write(main, 'pour "new"\n' + "1" + " + 1" * 100)
    launch(
        tmp_path,
        "run",
        main,
        "--policy",
        policy,
        "--authority",
        "operator",
        code=1,
        output="",
        error="AST nesting exceeds",
    )
    launch(
        tmp_path,
        "run-js",
        artifact,
        "--policy",
        policy,
        "--authority",
        "operator",
        code=1,
        output="",
        error="AST nesting exceeds",
    )
    assert artifact.read_bytes() == saved


@pytest.mark.parametrize("mode", ["ordinary", "guarded", "locked"])
def test_reference_import_size_limit_precedes_child_execution(tmp_path, mode):
    child = write(tmp_path / "child.thirsty", 'pour "child ran"\n')
    main = write(tmp_path / "main.thirsty", 'import "child.thirsty" as child\n')
    policy = write(tmp_path / "gate.tarl", POLICY)
    flags = []
    if mode == "guarded":
        flags = ["--path-guard-root", tmp_path]
    elif mode == "locked":
        project = PackageManager(str(tmp_path))
        project.generate_lock()
        assert project.write_lock()
        flags = ["--locked"]
    child.write_bytes(b'pour "child ran"\n//' + b"x" * MAX_SOURCE_BYTES)
    launch(
        tmp_path,
        "run",
        main,
        "--policy",
        policy,
        "--authority",
        "operator",
        *flags,
        code=1,
        output="",
        error="byte UTF-8 limit",
    )


def test_both_hosts_accept_the_common_entry_cap_and_refuse_excess(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node required for frontend limit parity")
    main = tmp_path / "main.thirsty"
    suffix = b"\npour 7\n"
    exact = b"//" + b"x" * (MAX_SOURCE_BYTES - 2 - len(suffix)) + suffix
    main.write_bytes(exact)
    policy = write(tmp_path / "gate.tarl", POLICY)
    launch(tmp_path, "build", main, "--policy", policy)
    launch(
        tmp_path,
        "run",
        main,
        "--policy",
        policy,
        "--authority",
        "operator",
        output="7\n",
    )
    launch(
        tmp_path,
        "run-js",
        main.with_suffix(".js"),
        "--policy",
        policy,
        "--authority",
        "operator",
        output="7\n",
    )
    main.write_bytes(exact + b"\n")
    launch(
        tmp_path,
        "run-js",
        main.with_suffix(".js"),
        "--policy",
        policy,
        "--authority",
        "operator",
        code=1,
        output="",
        error="byte UTF-8 limit",
    )
