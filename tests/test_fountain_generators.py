"""Check suspended fountain methods through the installed reference host."""

import pytest

from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.interpreter import Interpreter

from .test_js_source_modules import launch, write

OUTPUT = 'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n'


def run_method(root, text, **expected):
    program = write(root / "methods.thirsty", text)
    policy = write(root / "methods.tarl", OUTPUT)
    return launch(
        root, "run", program, "--policy", policy, "--authority", "tester", **expected
    )


def test_bound_generator_method_replays_with_live_receiver_and_lexical_scope(tmp_path):
    text = """drink mut closed = 0
glass make(seed: Int) {
    fountain Series {
        drink base: Int = 10
        glass* values(self, start: Int = 1, count: Int = start + 1)
            -> Unfold[Int] effects [] {
            drink mut index = 0
            cleanup {
                refill (index < count) {
                    yield seed + self.base + this.base + start + index
                    index = index + 1
                }
            } finally {
                closed = closed + 1
            }
        }
    }
    return new Series()
}
drink first = make(2)
drink second = make(7)
drink factory = first.values
drink items = factory(count: 2)
drink other = second.values(start: 2)
pour closed
for item in items { pour item; break }
pour closed
first.base = 20
pour [item for item in items]
pour [item for item in other]
pour closed
"""
    program, errors, _ = _check_source(text)
    assert not errors, errors
    formatted = format_program(program)
    assert "glass* values(self, start: Int = 1, count: Int = start + 1)" in formatted
    run_method(tmp_path, formatted, output="0\n23\n1\n[43, 44]\n[29, 30, 31]\n3\n")


def test_call_checks_arguments_before_traversal_and_yield_checks_items(tmp_path):
    text = """fountain Series {
    drink marker: Int = 7
    glass* values(offset: Int, item: Any) -> Unfold[Int] effects [] {
        yield this.marker + offset
        yield item
    }
}
drink series = new Series()
drink factory = series.values
spillage {
    factory("wrong", 0)
    pour "call accepted"
} error { pour "argument rejected" }
spillage { for value in factory(2, "wrong") { pour value } }
error { pour "item rejected" }
"""
    run_method(tmp_path, text, output="argument rejected\n9\nitem rejected\n")


@pytest.mark.parametrize(
    ("method_source", "consumer"),
    [
        (
            "glass* values(callback) effects [] { callback(); yield 1 }",
            "for value in series.values(sink) { pour value }",
        ),
        (
            'glass* values(callback) effects [write "stdout"] { callback(); yield 1 }',
            """glass prepare(callback) effects [] { return series.values(callback) }
for value in prepare(sink) { pour value }""",
        ),
        (
            'glass* values(callback) effects [write "stdout"] { callback(); yield 1 }',
            """glass make() effects [] { return new Series() }
for value in make().values(sink) { pour value }""",
        ),
        (
            """glass* values(callback) effects [write "stdout"] {
                cleanup { yield 1 } finally { callback() }
            }""",
            """glass take_first(items) effects [] { for value in items { break } }
take_first(series.values(sink))""",
        ),
    ],
    ids=["method", "producer", "instance", "consumer-finalizer"],
)
def test_live_restrictions_follow_method_traversal(tmp_path, method_source, consumer):
    text = f"""fountain Series {{ {method_source} }}
drink series = new Series()
glass sink() effects [write "stdout"] {{ pour "forbidden" }}
{consumer}
pour "completed"
"""
    run_method(tmp_path, text, code=2, output="", error="declared bound")


def test_generator_initializer_rejected_by_source_checker_and_runtime():
    _, errors, _ = _check_source("fountain Series { glass* init() { yield 1 } }")
    assert any("initializer cannot be a generator" in error.message for error in errors)

    program, errors, _ = _check_source(
        "fountain Series { glass* values() { yield 1 } }"
    )
    assert not errors, errors
    program.stmts[0].methods[0].name = "init"
    with pytest.raises(TypeError, match="initializer cannot be a generator"):
        Interpreter().interpret(program)


def test_node_build_refuses_fountains_with_generator_methods(tmp_path):
    program = write(
        tmp_path / "methods.thirsty",
        "fountain Series { glass* values() { yield 1 } }",
    )
    policy = write(tmp_path / "methods.tarl", OUTPUT)
    launch(tmp_path, "build", program, "--policy", policy, code=1, error="ClassDecl")
    assert not program.with_suffix(".js").exists()
