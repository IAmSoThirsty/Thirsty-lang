"""Homogeneous tuple annotations keep their types and constraints on both hosts."""

import shutil

import pytest

from utf.thirsty_lang import cli
from utf.thirsty_lang.mutable_contracts import MutableContracts
from utf.thirsty_lang.typesys import is_assignable, type_from_name

from .test_js_source_modules import launch, write


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("drink value: Tuple[Int] = [1]", "Tuple[Int]"),
        ("drink value: Tuple[Int, String]", "at most 1"),
        (
            "glass mismatch(values: Tuple[Int]) -> String { return values[0] }",
            "Int",
        ),
        (
            "glass mismatch(values: Tuple[Int]) -> Tuple[String] { return values[1:] }",
            "Tuple[Int]",
        ),
        (
            "glass mismatch(values: Tuple[Int]) -> Reservoir[String] { return [x for x in values] }",
            "Reservoir[Int]",
        ),
        (
            "glass mismatch(values: Tuple[Int]) { values[0] = 0 }",
            "indices cannot be assigned",
        ),
        (
            'glass mismatch(values: Tuple[Int]) { pour values["0"] }',
            "Sequence index must be an Int",
        ),
        (
            'glass mismatch(values: Tuple[Int]) { pour values[:"0"] }',
            "Slice bound must be an Int",
        ),
        (
            "glass mismatch(values: Tuple[Int]) { pour values + [1] }",
            "Tuple supports concatenation",
        ),
        (
            "glass mismatch(values: Tuple[Int], unknown: Any) -> Tuple[String] { return values * 2 }",
            "Tuple[Int]",
        ),
    ],
)
def test_checker_retains_tuple_element_and_sequence_types(source, message):
    _, diagnostics, _ = cli._check_source(source)
    assert diagnostics and any(message in item.message for item in diagnostics)


def test_tuple_covariance_keeps_nested_mutable_invariance():
    def descriptor(annotation):
        return type_from_name(annotation, require_known=True)

    assert str(descriptor("Tuple")) == "Tuple[Any]"
    assert is_assignable(descriptor("Tuple[Int]"), descriptor("Tuple[Float]"))
    assert not is_assignable(descriptor("Tuple[Float]"), descriptor("Tuple[Int]"))
    assert not is_assignable(
        descriptor("Tuple[Reservoir[Int]]"), descriptor("Tuple[Reservoir[Float]]")
    )


def test_reference_contract_requires_an_exact_tuple_and_bounds_member_validation():
    class ForeignTuple(tuple):
        pass

    registry = MutableContracts()
    expected = type_from_name("Tuple[Int]", require_known=True)
    registry.bind((((1, 2), expected), ((), expected)))
    for wrong in (ForeignTuple((1,)), [1], b"\x01", "1", (True,)):
        with pytest.raises(TypeError, match="typed value requires"):
            registry.bind(((wrong, expected),))
    with pytest.raises(TypeError, match="validation limit exceeded"):
        registry.bind((((0,) * 100_000, expected),))


def run(root, host, text, expected):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node is required for portable tuple contracts")
    source = write(root / "typed-tuple.thirsty", text)
    policy = write(root / "policy.tarl", "when true => ALLOW\n")
    if host == "run-js":
        launch(root, "build", source, "--policy", policy)
        source = source.with_suffix(".js")
    launch(
        root, host, source, "--policy", policy, "--authority", "reader", output=expected
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_tuple_operations_and_covariant_assignment(tmp_path, host):
    run(
        tmp_path,
        host,
        """import "thirst::collections" as collections
enum State { ready }
glass every_second(values: Tuple[Int]) -> Tuple[Int] effects [] {
    return values[::2]
}
drink items: Tuple[Int] = collections.tuple([1, 2, 3])
drink reversed: Tuple[Float] = items[::-1]
drink flags: Tuple[State] = collections.tuple([State.ready])
drink no_items: Tuple = collections.tuple()
pour flags[0] == State.ready
pour reversed[0]
pour (2 * (every_second(items) + items[:1]))[-2]
pour [value for value in reversed][2]
pour items[:0] == no_items
""",
        "True\n3\n3\n1\nTrue\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_tuple_checks_dynamic_bindings_arguments_results_and_writes(tmp_path, host):
    run(
        tmp_path,
        host,
        """import "thirst::collections" as collections
struct Record { values: Tuple[Int] }
glass hidden(value) -> Any { return value }
glass head(values: Tuple[Int]) -> Int { return values[0] }
glass forward(value: Any) -> Tuple[Int] { return value }
drink one: Tuple[Int] = collections.tuple([1])
drink mut current: Tuple[Int] = one
drink record = new Record(one)
drink erased: Any = collections.tuple(["wrong"])
spillage { drink wrong: Tuple = hidden([1]); pour "unexpected" }
error { pour "binding" }
spillage { head(erased); pour "unexpected" }
error { pour "parameter" }
spillage { forward(erased); pour "unexpected" }
error { pour "return" }
spillage { current = erased; pour "unexpected" }
error { pour "assignment" }
spillage { record.values = erased; pour "unexpected" }
error { pour "field" }
drink alias: Any = one
spillage { alias[0] = 99; pour "unexpected" }
error { pour "immutable" }
pour current[0]
pour record.values[0]
""",
        "binding\nparameter\nreturn\nassignment\nfield\nimmutable\n1\n1\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_tuple_validation_keeps_nested_alias_constraints_atomic(tmp_path, host):
    run(
        tmp_path,
        host,
        """import "thirst::collections" as collections
drink first: Any = [1]
drink candidate: Any = collections.tuple([first, ["wrong"]])
spillage { drink pairs: Tuple[Reservoir[Int]] = candidate; pour "unexpected" }
error { pour "rejected" }
first[0] = "unconstrained"
pour first[0]
first[0] = 8
drink pair: Tuple[Reservoir[Int]] = collections.tuple([first])
drink gradual: Reservoir[Tuple[Any]] = [pair]
drink checked: Reservoir[Tuple[Reservoir[Int]]] = gradual
spillage { first[0] = "wrong"; pour "unexpected" }
error { pour "constrained" }
drink alias: Any = checked
spillage { alias[0] = collections.tuple([["wrong"]]); pour "unexpected" }
error { pour "nested write" }
pour checked[0][0][0]
""",
        "rejected\nunconstrained\nconstrained\nnested write\n8\n",
    )
