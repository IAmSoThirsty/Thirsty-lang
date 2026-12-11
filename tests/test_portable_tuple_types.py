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


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("glass head(x: Tuple[Int, String]) -> String { return x[0] }", "Int"),
        ("glass head(x: Tuple[Int, String]) -> Int { return x[-1] }", "String"),
        (
            "glass head(x: Tuple[Int, String]) -> Int { return x[2] }",
            "outside the positional tuple",
        ),
        ("glass pick(x: Tuple[Int, String], i: Int) -> Int { return x[i] }", "String"),
        (
            "glass repeat(x: Tuple[Int, String], n: Int) -> Tuple[Int, String] { return n * x }",
            "Tuple",
        ),
        (
            "glass slice(x: Tuple[Int, String], n: Int) -> Tuple[Int, String] { return x[:n] }",
            "Tuple",
        ),
    ],
)
def test_positional_checker_keeps_known_positions_and_rejects_unknown_shapes(
    source, message
):
    _, diagnostics, _ = cli._check_source(source)
    assert any(message in item.message for item in diagnostics), diagnostics


def test_positional_types_keep_exact_length_and_writable_invariance():
    def descriptor(name):
        return type_from_name(name, require_known=True)

    pair = descriptor("Tuple[Int, String]")
    assert is_assignable(pair, descriptor("Tuple[Float, String]"))
    assert is_assignable(pair, descriptor("Tuple[Any]"))
    assert not is_assignable(pair, descriptor("Tuple[Int]"))
    assert not is_assignable(pair, descriptor("Tuple[Int, String, Int]"))
    assert not is_assignable(descriptor("Tuple[Any]"), pair)
    assert not is_assignable(
        descriptor("Reservoir[Tuple[Reservoir[Int], String]]"),
        descriptor("Reservoir[Tuple[Reservoir[Float], String]]"),
    )
    with pytest.raises(ValueError, match="2 to 64"):
        descriptor("Tuple[" + ", ".join(["Int"] * 65) + "]")


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_positional_tuples_keep_positions_across_aliases_and_sequence_operations(
    tmp_path, host
):
    run(
        tmp_path,
        host,
        """import "thirst::collections" as collections
type Pair[A, B] = Tuple[A, B]
glass turn(pair: Pair[Int, String]) -> Pair[String, Int] effects [] {
    return pair[::-1]
}
glass supply() -> Pair[Int, String] {
    return collections.tuple([7, "ready"])
}
drink supplier: Callable[Tuple[Any]] = supply
drink pair: Pair[Int, String] = supply()
drink expanded: Tuple[Int, String, String, Int] = pair + turn(pair)
drink repeated: Tuple[Int, String, Int, String] = 2 * pair
drink numbers: Tuple[Int, Int] = collections.tuple([1, 2])
drink widened: Tuple[Float] = numbers
pour turn(pair)[0]
pour pair[-2] + expanded[3]
pour repeated[3]
pour supplier()[0]
pour widened[1]
""",
        "ready\n14\nready\n7\n2\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_positional_contracts_validate_erased_values_and_leave_nested_writes_atomic(
    tmp_path, host
):
    run(
        tmp_path,
        host,
        """import "thirst::collections" as collections
glass inspect(pair: Tuple[Int, String]) -> Int { return pair[0] }
glass forward(value: Any) -> Tuple[Int, String] { return value }
drink short: Any = collections.tuple([1])
drink wrong: Any = collections.tuple([1, 2])
drink long: Any = collections.tuple([1, "ok", 2])
spillage { inspect(short); pour "unexpected" }
error { pour "short" }
spillage { inspect(wrong); pour "unexpected" }
error { pour "wrong slot" }
spillage { forward(long); pour "unexpected" }
error { pour "long" }
drink numbers: Reservoir[Int] = [3]
drink entries: Reservoir[Tuple[Reservoir[Int], String]] = [collections.tuple([numbers, "kept"])]
drink erased: Any = entries
drink widened: Reservoir[Tuple[Reservoir[Any], Any]] = erased
spillage { widened[0] = collections.tuple([["bad"], "replacement"]); pour "unexpected" }
error { pour "writable" }
spillage { widened[0][0][0] = "bad"; pour "unexpected" }
error { pour "aliased inner list" }
drink fresh: Any = []
spillage { drink bad: Tuple[Reservoir[Int], String] = collections.tuple([fresh, 9]); pour "unexpected" }
error { pour "atomic" }
push(fresh, "still free")
pour fresh[0]
pour entries[0][0][0]
pour entries[0][1]
""",
        "short\nwrong slot\nlong\nwritable\naliased inner list\natomic\nstill free\n3\nkept\n",
    )
