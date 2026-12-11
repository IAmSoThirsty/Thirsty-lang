"""Portable guest iteration uses the receiver's governed Unfold producer."""

import pytest

from utf.thirsty_lang.ast import IterableFountainDecl
from utf.thirsty_lang.cli import _check_source, _transpile_to_js
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.interpreter import Interpreter
from utf.thirsty_lang.lsp_source import analyze_document

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import build, policy_file, run, write

ALLOW_OUTPUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_fountain_replays_in_loops_generators_and_comprehensions(tmp_path):
    source = """drink mut opens = 0
drink mut closes = 0
fountain Sequence implements Iterable {
    drink start: Int = 2
    drink offset = 1

    glass* iterate(self) -> Unfold[Int] effects [] {
        opens = opens + 1
        cleanup {
            yield self.start
            yield this.start + self.offset
        } finally {
            closes = closes + 1
        }
    }
}

glass* lifted(sequence) -> Unfold[Int] effects [] {
    for value in sequence { yield value + 10 }
}

drink sequence = new Sequence()
pour opens
for value in sequence { pour value; break }
pour closes
sequence.start = 5
pour [value for value in lifted(sequence)]
pour [value for source in [sequence, sequence] for value in source thirsty value > 5]
drink fields = {label: value for label in ["value"] for value in sequence thirsty value == 5}
pour fields["value"]
pour opens
pour closes
"""
    parsed, errors, _ = _check_source(source)
    assert not errors, errors
    assert isinstance(parsed.stmts[2], IterableFountainDecl)
    formatted = format_program(parsed)
    assert "fountain Sequence implements Iterable" in formatted
    assert "drink offset = 1" in formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted, ALLOW_OUTPUT + DENY),
        output="0\n2\n1\n[15, 16]\n[6, 6]\n5\n5\n5\n",
    )


def test_imported_fountain_can_supply_a_producer(tmp_path):
    dependency = write(
        tmp_path / "sequences.thirsty",
        """drink start = 8
fountain Sequence implements Iterable {
    glass* iterate() -> Unfold[Int] effects [] { yield start }
}
""",
    )
    entry = write(
        tmp_path / "program.thirsty",
        """import "sequences.thirsty" as sequences
drink sequence = sequences.Sequence()
pour [item for item in sequence]
""",
    )
    policy = policy_file(tmp_path, dependency)
    artifact = build(tmp_path, entry, policy)
    run(tmp_path, entry, policy, output="[8]\n")
    run(tmp_path, artifact, policy, output="[8]\n")


def test_ordinary_adapter_can_return_an_unfold_and_preserves_none_items(tmp_path):
    source = """import "thirst::iter" as iter

glass step(n: Int) effects [] {
    thirsty (n == 0) { return [none, 1] }
    thirsty (n == 1) { return [12, 2] }
    return none
}

fountain Sequence implements Iterable {
    glass iterate() -> Unfold effects [] { return iter.unfold(0, step) }
}
pour [value for value in new Sequence()]
"""
    policy = 'when action == "import" and target == "thirst::iter" => ALLOW\n'
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy + ALLOW_OUTPUT + DENY),
        output="[None, 12]\n",
    )


@pytest.mark.parametrize("restricted", ["method", "instance", "consumer"])
@pytest.mark.parametrize("during_close", [False, True], ids=["pull", "close"])
def test_borrowed_unfold_keeps_fountain_and_consumer_restrictions(
    tmp_path, restricted, during_close
):
    effect = 'pour "forbidden"'
    body = (
        f"cleanup {{ yield 1 }} finally {{ {effect} }}"
        if during_close
        else f"yield 1; {effect}"
    )
    method_effects = "[]" if restricted == "method" else '[write "stdout"]'
    setup = (
        """glass restricted_create(source) effects [] { return new Sequence(source) }
drink sequence = restricted_create(produce())"""
        if restricted == "instance"
        else "drink sequence = new Sequence(produce())"
    )
    loop = "for value in input " + ("{ break }" if during_close else "{}")
    traverse = (
        f"glass restricted(input) effects [] {{ {loop} }}\nrestricted(sequence)"
        if restricted == "consumer"
        else loop.replace("input", "sequence")
    )
    source = f"""glass* produce() -> Unfold[Int] effects [write "stdout"] {{ {body} }}
fountain Sequence implements Iterable {{
    drink producer
    glass init(source) {{ this.producer = source }}
    glass iterate() -> Unfold[Int] effects {method_effects} {{ return this.producer }}
}}
{setup}
{traverse}
pour "unreachable"
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        code=2,
        output="",
        error="declared bound",
    )


@pytest.mark.parametrize(
    "borrowed_generator", [True, False], ids=["generator", "steps"]
)
def test_borrowed_unfold_preserves_yield_type_checks(tmp_path, borrowed_generator):
    producer = (
        """glass* create(value: Any) -> Unfold[Int] effects [] { yield value }
drink producer = create("invalid")"""
        if borrowed_generator
        else """import "thirst::iter" as iter
glass step(state) effects [] { return ["invalid", 2] }
drink producer: Unfold[Int] = iter.unfold(1, step)"""
    )
    source = f"""{producer}
fountain Sequence implements Iterable {{
    glass iterate() -> Unfold effects [] {{ return producer }}
}}
spillage {{
    for item in new Sequence() {{ pour item }}
}} error {{ pour "item rejected" }}
"""
    imports = 'when action == "import" and target == "thirst::iter" => ALLOW\n'
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, imports + ALLOW_OUTPUT + DENY),
        output="item rejected\n",
    )


@pytest.mark.parametrize("terminal", [False, True], ids=["ordinary", "terminal"])
def test_adapter_closes_only_for_ordinary_traversal_exit(tmp_path, terminal):
    loop = "restricted(sink)" if terminal else 'throw "consumer stopped"'
    source = f"""glass* items() -> Unfold[Int] effects [write "stdout"] {{
    cleanup {{ yield 7 }} finally {{ pour "closed" }}
}}
drink producer = items()
fountain Sequence implements Iterable {{
    glass iterate() -> Unfold effects [write "stdout"] {{ return producer }}
}}
glass sink() effects [write "stdout"] {{ pour "forbidden" }}
glass restricted(callback) effects [] {{ callback() }}
spillage {{
    for value in new Sequence() {{ {loop} }}
}} error {{ pour "caught" }}
"""
    program = compile_program(tmp_path, source, ALLOW_OUTPUT + DENY)
    if terminal:
        run_both(tmp_path, *program, code=2, output="", error="declared bound")
    else:
        run_both(tmp_path, *program, output="closed\ncaught\n")


def test_protocol_is_explicit_and_invalid_dynamic_returns_fail_before_delivery(
    tmp_path,
):
    source = """fountain Plain {
    glass* iterate() -> Unfold[Int] effects [write "stdout"] {
        pour "unexpected"
        yield 1
    }
}
fountain Incorrect implements Iterable {
    glass iterate() effects [] { return [1] }
}
spillage { for item in new Plain() { pour item } }
error { pour "non-iterable" }
spillage { for item in new Incorrect() { pour item } }
error { pour "bad producer" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        output="non-iterable\nbad producer\n",
    )


@pytest.mark.parametrize(
    ("tail", "part"),
    [
        ("implements Other {}", "expected Iterable"),
        ("implements Iterable { value: Int }", "one iterate method"),
        (
            "implements Iterable { glass iterate() requires true { return none } }",
            "without contract clauses",
        ),
        ("implements Iterable { glass iterate(n: Int = 2) { return n } }", "takes no"),
        (
            'implements Iterable { glass iterate() -> String { return "bad" } }',
            "must return an Unfold",
        ),
    ],
)
def test_invalid_protocol_declarations_fail_checking(tail, part):
    _, diagnostics, _ = _check_source("fountain Sequence " + tail)
    assert any(part in error.message for error in diagnostics)


def test_iterable_fountain_is_a_class_in_the_editor_outline():
    diagnostics, symbols = analyze_document(
        "fountain Sequence implements Iterable { glass* iterate() { yield 1 } }"
    )
    assert not diagnostics
    assert [(entry["name"], entry["kind"]) for entry in symbols] == [("Sequence", 5)]
    assert [(entry["name"], entry["kind"]) for entry in symbols[0]["children"]] == [
        ("iterate", 6)
    ]


def test_runtime_and_compiler_refuse_incomplete_protocol_ast():
    program, diagnostics, _ = _check_source(
        "fountain Sequence implements Iterable { glass* iterate() { yield 1 } }"
    )
    assert not diagnostics, diagnostics
    program.stmts[0].methods.clear()
    with pytest.raises(ValueError, match="one iterate method"):
        Interpreter().interpret(program)
    with pytest.raises(ValueError, match="one iterate method"):
        _transpile_to_js(program, policy=DENY)
