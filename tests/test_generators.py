"""Suspended generator bodies agree on the reference and governed Node hosts."""

import json
import os

import pytest

from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.formatter import format_program

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_stdin import assert_result, invoke
from .test_js_source_modules import launch, write

ALLOW_OUTPUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


@pytest.mark.parametrize("anonymous", [False, True], ids=["named", "anonymous"])
def test_suspension_and_replay_with_lexical_closure(tmp_path, anonymous):
    source = """drink mut pulls = 0
glass make(base: Int) {
    glass* squares(count: Int = 3) -> Unfold[Int] effects [] {
        drink mut n = 0
        refill (n < count) {
            pulls = pulls + 1
            yield base + n * n
            n = n + 1
        }
    }
    return squares
}
drink factory = make(10)
drink values = factory()
pour pulls
for item in values { pour item; break }
pour pulls
pour [item for item in values]
pour pulls
pour [item for item in factory(count: 2)]
pour pulls
"""
    if anonymous:
        source = source.replace("glass* squares(", "drink squares = glass*(")
    parsed, errors, _ = _check_source(source)
    assert not errors, errors
    source = format_program(parsed)
    if anonymous:
        assert "glass*(count: Int = 3) -> Unfold[Int] effects []" in source
    path, artifact, policy = compile_program(tmp_path, source, ALLOW_OUTPUT + DENY)
    run_both(
        tmp_path,
        path,
        artifact,
        policy,
        output="0\n10\n1\n[10, 11, 14]\n4\n[10, 11]\n6\n",
    )
    manifest = json.loads(
        path.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    name = "<lambda>" if anonymous else "squares"
    info = next(entry for entry in manifest["functions"] if entry["name"] == name)
    assert info["generator"] and info["return_type"] == "Unfold[Int]"
    assert info["effect_bound"] == [] and info["defaulted_parameters"] == ["count"]


def test_anonymous_generator_supports_recursion_and_immediate_construction(tmp_path):
    source = """drink count_up = glass*(n: Int) -> Unfold[Int] effects [] {
    thirsty (n > 0) {
        for item in count_up(n - 1) { yield item }
        yield n
    }
}
glass*() effects [] { yield 99 }();
pour [item for item in count_up(n: 3)]
pour [item for item in glass*() { yield "inline" }()][0]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        output="[1, 2, 3]\ninline\n",
    )


def test_control_flow_and_recovery_continue_after_yield(tmp_path):
    source = """glass* values() -> Unfold[Int] {
    refill (drink i = 0; i < 4; i = i + 1) {
        thirsty (i == 0) { continue }
        thirsty (i == 3) { break }
        for j in [1, 2] {
            spillage {
                yield i * 10 + j
                thirsty (j == 2) { throw 8 }
            } error (n) { yield n }
        }
    }
    times (2) { yield 5 }
    return;
    yield 99
}
pour [item for item in values()]
"""
    program, diagnostics, _ = _check_source(source)
    assert not diagnostics, diagnostics
    formatted = format_program(program)
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted),
        output="[11, 12, 8, 21, 22, 8, 5, 5]\n",
    )


@pytest.mark.parametrize("anonymous", [False, True], ids=["named", "anonymous"])
def test_ordinary_cleanup_can_complete_before_or_after_yield(tmp_path, anonymous):
    source = """glass* values() -> Unfold[Int] effects [write "stdout"] {
    cleanup { pour "begin" } finally { pour "begin done" }
    yield 4
    cleanup { pour "end" } finally { pour "end done" }
}
for item in values() { pour item; break }
pour "second"
for item in values() { pour item }
"""
    if anonymous:
        source = source.replace("glass* values(", "drink values = glass*(")
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        output="begin\nbegin done\n4\nsecond\nbegin\nbegin done\n4\nend\nend done\n",
    )


def test_formatter_keeps_yield_and_bare_return_statement_boundaries(tmp_path):
    source = """glass* values() -> Unfold[Int] {
    yield 7;
    -1;
    yield 9;
    return;
    -2;
    yield 11;
}
pour [item for item in values()]
"""
    program, diagnostics, _ = _check_source(source)
    assert not diagnostics, diagnostics
    formatted = format_program(program)
    assert "yield 7;\n" in formatted
    assert "return;;" not in formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted),
        output="[7, 9]\n",
    )


@pytest.mark.parametrize(
    "source, diagnostic",
    [
        ('glass* one() -> Unfold[Int] { yield "wrong" }', "Int"),
        ("glass* one() -> Int { yield 1 }", "must be Unfold"),
        ("glass* one() { return 1 }", "bare return"),
        ("glass* one() { cleanup {} finally { yield 1 } }", "cannot suspend"),
        (
            "glass* one() { refill (true) { cleanup { yield 1 } finally { continue } } }",
            "cannot transfer to an enclosing loop",
        ),
    ],
)
@pytest.mark.parametrize("anonymous", [False, True], ids=["named", "anonymous"])
def test_invalid_generator_forms_fail_the_checker(source, diagnostic, anonymous):
    if anonymous:
        source = source.replace("glass* one(", "drink one = glass*(")
    _, errors, _ = _check_source(source)
    assert any(diagnostic in error.format() for error in errors)


@pytest.mark.parametrize(
    "source",
    ["glass* producer() ] yield 1 }", "drink producer = glass*() ] yield 1 }"],
    ids=["named", "anonymous"],
)
def test_generator_requires_opening_brace(source):
    _, errors, _ = _check_source(source)
    assert any("Expected LBRACE" in error.message for error in errors)


def test_anonymous_generator_checks_effect_bound():
    _, errors, _ = _check_source(
        'drink producer = glass*() effects [] { yield 1; pour "denied" }'
    )
    assert any("declared bound" in error.message for error in errors)


@pytest.mark.parametrize("anonymous", [False, True], ids=["named", "anonymous"])
def test_typed_generator_rejects_a_dynamic_invalid_item_before_loop_body(
    tmp_path, anonymous
):
    source = """glass* values(value: Any) -> Unfold[Int] {
    yield 2
    yield value
}
spillage { for item in values("wrong") { pour item } }
error { pour "item rejected" }
"""
    if anonymous:
        source = source.replace("glass* values(", "drink values = glass*(")
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="2\nitem rejected\n",
    )


def test_anonymous_generator_bound_follows_dynamic_callback_after_yield(tmp_path):
    source = """glass print_value() effects [write "stdout"] { pour "unexpected" }
drink factory = glass*(callback: Any) -> Unfold[Int] effects [] {
    yield 1
    callback()
}
spillage { for item in factory(print_value) { pour item } }
error { pour "caught" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        code=2,
        error="governance denied",
        output="1\n",
    )


def test_transitive_module_generator_and_contextual_yield_name(tmp_path):
    write(
        tmp_path / "factory.thirsty",
        """glass yield(value: Int) -> Int { return value * 2 }
glass* pairs() -> Unfold[Int] {
    yield yield(4)
    yield yield(5)
}
""",
    )
    source = """import "factory.thirsty" as factory
pour [item for item in factory.pairs()]
pour factory.yield(6)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="[8, 10]\n12\n",
    )


@pytest.mark.parametrize("restriction", ["creator", "consumer"])
@pytest.mark.parametrize("anonymous", [False, True], ids=["named", "anonymous"])
def test_later_pull_rechecks_creator_and_consumer_bounds(
    tmp_path, restriction, anonymous
):
    source = """glass* values() -> Unfold[Int] effects [write "stdout"] {
    yield 4
    pour "unexpected"
    yield 5
}
"""
    if anonymous:
        source = source.replace("glass* values(", "drink values = glass*(")
    if restriction == "creator":
        source += """glass make() -> Unfold[Int] effects [] { return values() }
drink recipe = make()
for item in recipe { pour item }
"""
    else:
        source += """glass use(recipe: Unfold[Int]) effects [] {
    for item in recipe {}
}
spillage { use(values()) } error { pour "caught" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        code=2,
        error="governance denied",
        output="4\n" if restriction == "creator" else "",
    )


@pytest.mark.parametrize("anonymous", [False, True], ids=["named", "anonymous"])
def test_resumed_infinite_body_is_stopped_and_cannot_be_caught(tmp_path, anonymous):
    source = """glass* values() -> Unfold[Int] {
    yield 7
    refill (true) {}
}
spillage { for item in values() { pour item } } error { pour "caught" }
"""
    if anonymous:
        source = source.replace("glass* values(", "drink values = glass*(")
    entry, artifact, policy = compile_program(tmp_path, source)
    for host, program in (("run", entry), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            100,
            code=1,
            error="step limit exceeded",
            output="7\n",
        )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_generator_break_leaves_the_next_line_unread(tmp_path, host):
    source = """glass* lines() -> Unfold[String] effects [read "stdin"] {
    refill (true) {
        drink mut line: String
        sip line
        yield line
    }
}
for line in lines() { pour line; break }
"""
    entry, artifact, policy = compile_program(
        tmp_path,
        source,
        'when action == "read" and target == "stdin" => ALLOW\n' + ALLOW_OUTPUT + DENY,
    )
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as feed:
            feed.write(b"first\nnext\n")
        result = invoke(
            host, entry if host == "run" else artifact, policy, stdin=reader
        )
        assert_result(result, 0, b"first\n")
        assert os.read(reader, 64) == b"next\n"
    finally:
        os.close(reader)
