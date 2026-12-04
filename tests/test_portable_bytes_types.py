"""Immutable bytes participate in checked contracts on both execution hosts."""

import shutil

import pytest

from utf.thirsty_lang import cli
from utf.thirsty_lang.mutable_contracts import MutableContracts
from utf.thirsty_lang.typesys import BytesType, is_assignable, type_from_name

from .test_js_source_modules import launch, write


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ('drink value: Bytes = "text"', "Bytes"),
        ("drink value: Bytes = [0, 255]", "Bytes"),
        ('glass accept(data: Bytes) {}\naccept("text")', "Bytes"),
        ("glass bad(data: Bytes) -> String { return data[0] }", "Int"),
        (
            "glass bad(data: Bytes) -> Reservoir[String] { return [x for x in data] }",
            "Reservoir[Int]",
        ),
        ('glass bad(data: Bytes) { pour data["0"] }', "Sequence index must be an Int"),
        ('glass bad(data: Bytes) { pour data[:"0"] }', "Slice bound must be an Int"),
        ("glass bad(data: Bytes) { data[0] = 1 }", "Bytes indices cannot be assigned"),
        ("glass bad(data: Bytes) { pour data - data }", "Bytes support concatenation"),
        ("glass bad(data: Bytes) { pour data * true }", "Bool operands"),
        ("drink value: Bytes[Int]", "unknown generic type 'Bytes'"),
    ],
)
def test_checker_distinguishes_bytes_from_other_sequence_types(source, message):
    _, diagnostics, _ = cli._check_source(source)
    assert diagnostics and any(message in issue.message for issue in diagnostics)


def test_reference_contract_validates_exact_immutable_bytes():
    expected = type_from_name("Bytes", require_known=True)
    assert type(expected) is BytesType and str(expected) == "Bytes"
    assert not is_assignable(type_from_name("String"), expected)
    contracts = MutableContracts()
    contracts.bind(((b"\x00\xff", expected),))
    for wrong in (bytearray(b"\xff"), memoryview(b"a"), (0, 255), [0, 255], "text"):
        with pytest.raises(TypeError, match="Bytes"):
            contracts.bind(((wrong, expected),))


def run(root, host, text, expected):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node is required for portable Bytes contracts")
    source = write(root / "typed-bytes.thirsty", text)
    policy = write(root / "policy.tarl", "when true => ALLOW\n")
    if host == "run-js":
        launch(root, "build", source, "--policy", policy)
        source = source.with_suffix(".js")
    launch(
        root, host, source, "--policy", policy, "--authority", "reader", output=expected
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_exact_bytes_bindings_and_sequence_results(tmp_path, host):
    text = """import "thirst::collections" as collections
struct Frame { field: Bytes }
glass answer(data: bytes) -> Reservoir[Int] effects [] {
    drink joined: Bytes = (data[1:] + data[:1]) * 2
    return [part for part in joined]
}
drink data: Bytes = collections.bytes([0, 255, 13, 10])
drink frame = new Frame(data)
drink mut saved: Bytes
saved = frame.field
pour saved[-1]
pour saved[0] == 0
pour answer(saved)[4]
pour (2 * saved)[-2]
pour saved[:0] == collections.bytes()
"""
    run(tmp_path, host, text, "10\nTrue\n255\n13\nTrue\n")


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_wrong_dynamic_values_fail_at_all_bytes_contracts(tmp_path, host):
    text = """import "thirst::collections" as collections
struct Frame { field: Bytes }
glass hidden(x) -> Any { return x }
glass checked(data: Bytes) -> Int { return data[0] }
glass wrong_result(data) -> Bytes { return data }
drink ok: Bytes = collections.bytes([255])
drink mut saved: Bytes = ok
drink frame = new Frame(ok)
drink many: Reservoir[Bytes] = [ok]
drink alias: Any = many
spillage { drink bad: Bytes = hidden("255"); pour "accepted" }
error { pour "binding" }
spillage { checked(hidden(collections.tuple([255]))); pour "accepted" }
error { pour "argument" }
spillage { wrong_result(hidden([255])); pour "accepted" }
error { pour "result" }
spillage { saved = hidden([255]); pour "accepted" }
error { pour "assignment" }
spillage { new Frame(hidden("255")); pour "accepted" }
error { pour "field" }
spillage { frame.field = hidden("255"); pour "accepted" }
error { pour "field assignment" }
spillage { alias[0] = hidden("255"); pour "accepted" }
error { pour "nested mutation" }
spillage { hidden(collections.bytes([37, 115])) % hidden(ok); pour "accepted" }
error { pour "remainder" }
pour saved[0]
pour frame.field[0]
pour many[0][0]
"""
    run(
        tmp_path,
        host,
        text,
        "binding\nargument\nresult\nassignment\nfield\nfield assignment\nnested mutation\nremainder\n255\n255\n255\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_existing_nominal_declaration_can_shadow_bytes(tmp_path, host):
    text = """struct Bytes { original: Int }
glass read(data: Bytes) -> Int { return data.original }
drink nominal: Bytes = new Bytes(8)
pour read(nominal)
"""
    run(tmp_path, host, text, "8\n")
