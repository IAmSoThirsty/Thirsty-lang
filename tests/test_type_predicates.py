"""Portable runtime type tests prove branch-local facts without granting effects."""

import pytest

from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.formatter import format

from .test_branch_narrowing import run_both
from .test_js_source_modules import build, launch, policy_file, run, write


def test_scalar_aliases_short_circuit_and_contextual_identifier(tmp_path):
    text = """type Identity[T] = T
type Label = Identity[String]
glass is(value: Int) -> Int { return value + 1 }
glass describe(value: Any, first: Bool) -> String {
    thirsty ((first and value is Label) or (not first and value is String)) {
        return value + "!"
    }
    return "other"
}
glass observed() -> Int { pour "called"; return 7 }
pour is(2)
pour describe("hello", true)
pour describe("world", false)
pour describe(3, true)
pour observed() is Float
pour false is Int
pour 2.5 is Int
pour none is Void
pour 0 is Any
pour not 8 is String
pour (true and true) is Bool
"""
    program, errors, _ = _check_source(text)
    assert not errors
    rendered = format(program)
    assert "glass is(" in rendered
    assert "(true and true) is Bool" in rendered
    assert not _check_source(rendered)[1]
    run_both(
        tmp_path,
        rendered,
        "3\nhello!\nworld!\nother\ncalled\nTrue\nFalse\nFalse\nTrue\nTrue\nTrue\nTrue\n",
    )


def test_nominal_aliases_and_foreign_names_match_by_declaration(tmp_path):
    directory = tmp_path / "app"
    dependency = write(
        directory / "record.thirsty",
        """struct Record { count: Int }
glass make() -> Record { return Record(42) }
glass owns(item: Any) -> Bool { return item is Record }
""",
    )
    entry = write(
        directory / "entry.thirsty",
        """import "record.thirsty" as remote
struct Record { count: Int }
type Local = Record
enum State { Ready(value: Int) }
enum Other { Ready(value: Int) }
interface Convert { apply(value: Int) -> Int }
glass increase(value: Int) -> Int { return value + 1 }
glass process(item: Any) -> Int {
    thirsty (item is Convert) { return item.apply(6) }
    return 0
}
glass count(item: Any) -> Int {
    thirsty (item is Local) { return item.count }
    return 0
}
drink local = Record(9)
drink foreign = remote.make()
pour local is Local
pour foreign is Local
pour remote.owns(local)
pour remote.owns(foreign)
pour Record is Local
pour State.Ready(1) is State
pour Other.Ready(1) is State
pour count(local)
pour count(foreign)
pour process(Convert(increase))
""",
    )
    policy = policy_file(directory, dependency)
    compiled = build(directory, entry, policy)
    for path in (entry, compiled):
        run(
            directory,
            path,
            policy,
            output="True\nFalse\nFalse\nTrue\nFalse\nTrue\nFalse\n9\n0\n7\n",
        )


def test_immutable_branch_and_fallthrough_refine_known_alternatives(tmp_path):
    run_both(
        tmp_path,
        """glass exact(maybe: Quenched[Int]) -> Int {
    drink current = condense maybe
    thirsty (current is Void) { return 0 }
    drink required: Int = current
    return required + 1
}
glass narrowed(value: Float) -> Int {
    thirsty (value is Int) { return value }
    return 0
}
pour exact(quenched())
pour exact(quenched(6))
pour narrowed(3)
pour narrowed(3.5)
""",
        "0\n7\n3\n0\n",
    )


@pytest.mark.parametrize(
    "source, part",
    [
        ("pour [1] is Reservoir[Int]\n", "scalar or a declared nominal type"),
        ("pour 7 is UnknownType\n", "Unknown type"),
        (
            "glass f(x: Any) { thirsty (x is String) { drink bad: Int = x } }",
            "cannot assign String",
        ),
        (
            "drink box: Quenched[Int] = quenched(5)\ndrink input = condense box\ndrink mut copy = input\n"
            "thirsty (copy is Int) { drink bad: Int = copy }",
            "cannot assign",
        ),
        (
            "drink box: Quenched[Int] = quenched(5)\ndrink input = condense box\n"
            "thirsty (input is Int or true) { drink bad: Int = input }",
            "cannot assign",
        ),
    ],
)
def test_bad_targets_and_unproven_assignments_are_diagnostic(source, part):
    _, errors, _ = _check_source(source)
    assert any(part.lower() in error.message.lower() for error in errors), errors


def test_type_test_does_not_swallow_denied_operand_effect(tmp_path):
    run_both(
        tmp_path,
        'glass read() -> Int { pour "forbidden"; return 1 }\n'
        'thirsty (read() is Int) { pour "also forbidden" }\n',
        "",
        policy_text="when true => DENY\n",
        code=2,
        error="denied",
    )


def test_contextual_is_at_start_of_line_preserves_ordinary_calls(tmp_path):
    run_both(
        tmp_path,
        "glass is(value: Int) { pour value }\ndrink previous = 1\n"
        "previous\nis(7)\npour previous is Int\n",
        "7\nTrue\n",
    )


def test_standalone_js_rejects_the_unsupported_runtime(tmp_path):
    entry = write(tmp_path / "program.thirsty", "drink main = 1 is Int\n")
    launch(
        tmp_path,
        "build",
        entry,
        "--target",
        "js",
        "--allow-governance-loss",
        code=1,
        error="TypeTest",
    )


def test_native_range_decimal_and_bytes_use_guest_representations(tmp_path):
    run_both(
        tmp_path,
        """import "thirst::binary" as binary
import "thirst::decimal" as decimal
import "thirst::range" as ranges
drink reading = decimal.parse("3.14")
drink indexes = ranges.between(1, 4)
drink wire = binary.encode_int(17, 2, "big", false)
pour reading is Decimal
pour reading is Float
pour 3.14 is Decimal
pour indexes is Range
pour [1, 2, 3] is Range
pour wire is Bytes
pour "17" is Bytes
""",
        "True\nFalse\nFalse\nTrue\nFalse\nTrue\nFalse\n",
    )


def test_nominal_probe_before_initialization_fails_closed_on_both_hosts(tmp_path):
    run_both(
        tmp_path,
        "glass accepts(value: Any) -> Bool { return value is Event }\n"
        "pour accepts(1)\nenum Event { Ready }\n",
        "",
        code=1,
        error="has not been initialized",
    )
