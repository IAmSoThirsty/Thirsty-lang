"""Keep comments and parsed meaning across real source formatter entry points."""

import pytest

from utf.thirsty_lang.formatter import FormatSafetyError, format_source

from .test_js_source_modules import launch, write


def test_nested_and_inline_comments_keep_their_text_and_order():
    source = """// banner
module report: governed // review context
/* multi
   /* nested */
   block */
shield{pour "literal // not a comment" /* note */ // tail
}
"""
    formatted = format_source(source)
    assert "module report: governed // review context" in formatted
    assert "/* multi\n   /* nested */\n   block */" in formatted
    assert '    pour "literal // not a comment" /* note */ // tail' in formatted
    assert formatted.startswith("// banner\n") and formatted.endswith("}\n")
    assert format_source(formatted) == formatted


def test_comments_at_delimiter_edges_and_end_of_file():
    source = """drink value=(1/* literal */+2); // use the sum
pour /* operator context */value
// end"""
    formatted = format_source(source)
    assert formatted.index("/* literal */") < formatted.index("// use the sum")
    assert formatted.index("/* operator context */") < formatted.index("// end")
    assert format_source(formatted) == formatted


def test_comment_only_file():
    source = "// report\n/* details */"
    assert format_source(source) == "// report\n/* details */\n"


def test_cli_formats_tscg_symbols_and_keeps_check_read_only(tmp_path):
    original = "symbol    report_guard // audit marker\n"
    path = write(tmp_path / "guard.tscg", original)
    launch(tmp_path, "fmt", "--check", path, code=1)
    assert path.read_bytes() == original.encode()
    launch(tmp_path, "fmt", path)
    assert path.read_text(encoding="utf-8") == "symbol report_guard // audit marker\n"
    launch(tmp_path, "fmt", "--check", path)


def test_invalid_comment_and_syntax_are_refused():
    with pytest.raises(FormatSafetyError, match="refusing to format malformed source"):
        format_source("drink x = 1 /* unterminated")


def test_grouping_can_simplify_without_discarding_comments():
    source = "pour (/* keep the annotation */(1))\n"
    expected = "pour /* keep the annotation */ 1\n"
    assert format_source(source) == expected
    assert format_source(expected) == expected


def test_standalone_block_retains_its_local_scope(tmp_path):
    source = "drink value=1\n{drink value=2 // local binding\npour value}\npour value\n"
    path = write(tmp_path / "scope.thirsty", source)
    policy = write(
        tmp_path / "scope.tarl",
        'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n',
    )
    launch(tmp_path, "fmt", path)
    assert (
        "\n{\n    drink value = 2 // local binding\n    pour value\n}\n"
        in path.read_text(encoding="utf-8")
    )
    launch(tmp_path, "fmt", "--check", path)
    launch(
        tmp_path,
        "run",
        path,
        "--policy",
        policy,
        "--authority",
        "operator",
        output="2\n1\n",
    )
