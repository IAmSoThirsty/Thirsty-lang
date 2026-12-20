"""Native dictionary capacity protects writes without blocking replacements."""

import json
import tomllib
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import StringIO
from threading import Barrier

import pytest

from utf.thirsty_lang import toml_codec
from utf.thirsty_lang.module_system import (
    STDLIB_MODULES,
    _decode_yaml,
    _unique_json_object,
)
from utf.thirsty_lang.mutable_contracts import (
    MAX_DICTIONARY_ENTRIES,
    checked_removal,
    checked_setitem,
)

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe


def test_reference_growth_claims_one_remaining_slot_and_allows_replacement():
    maximum = MAX_DICTIONARY_ENTRIES
    target = dict.fromkeys(range(maximum - 1), 0)
    ready = Barrier(2, timeout=10)

    def try_insert(key):
        ready.wait()
        try:
            checked_setitem(target, key, 1)
            return True
        except ValueError as error:
            assert str(error) == "Dictionary entry limit exceeded"
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(try_insert, maximum + offset) for offset in (0, 1)]
        outcomes = [job.result(timeout=10) for job in jobs]
    assert outcomes.count(True) == 1
    assert len(target) == maximum

    checked_setitem(target, 0, 8)
    assert target[0] == 8
    with pytest.raises(ValueError, match="Dictionary entry limit exceeded"):
        checked_setitem(target, "rejected", 9)
    assert "rejected" not in target
    assert checked_removal(target, lambda: target.pop(0)) == 8
    checked_setitem(target, "replacement slot", 17)
    assert target["replacement slot"] == 17
    assert len(target) == maximum


def test_node_builder_and_mutable_writes_share_the_real_boundary(tmp_path):
    run_node_probe(
        tmp_path,
        f"const expectedLimit = {MAX_DICTIONARY_ENTRIES};\n"
        r"""
const assert = require('node:assert/strict');
assert.equal(__dictionaryEntryLimit, expectedLimit);

let overflowProjectionRan = false;
function* entries() {
  for (let index = 0; index < expectedLimit; index++) yield [() => String(index), () => 1n];
  yield [() => 'overflow', () => { overflowProjectionRan = true; return 2n; }];
}
assert.throws(() => __dict(entries(), 'builder'), /Dictionary entry limit exceeded/);
assert.equal(overflowProjectionRan, false);

const data = new Map();
for (let index = 0; index < expectedLimit; index++) data.set(String(index), 1n);
const jsonSet = __json().get('set');
assert.equal(__set(5n, data, '0', 'probe'), 5n);
assert.equal(__setMember(6n, data, '1', 'probe'), 6n);
assert.equal(jsonSet(data, '2', 7n), data);
assert.equal(data.get('2'), 7n);
assert.throws(() => __set(9n, data, 'fresh', 'probe'), /Dictionary entry limit exceeded/);
assert.throws(() => __setMember(9n, data, 'fresh', 'probe'), /Dictionary entry limit exceeded/);
assert.throws(() => jsonSet(data, 'fresh', 9n), /Dictionary entry limit exceeded/);
assert.equal(data.has('fresh'), false);
assert.equal(data.size, expectedLimit);
assert.equal(data.delete('0'), true);
jsonSet(data, 'fresh', 9n);
assert.equal(data.get('fresh'), 9n);
assert.equal(data.size, expectedLimit);
""",
    )


def test_compiled_dictionary_builders_and_typed_writes_preserve_their_contracts(
    tmp_path,
):
    source = """import "thirst::json" as json
import "thirst::collections" as collections
drink shared: Any = {"keep": 1}
drink typed: Dict[String, Int] = shared
shared.keep = 2
shared["keep"] = 3
json.set(shared, "keep", 4)
spillage { json.set(shared, "keep", "bad"); pour "unexpected" }
error { pour "type refused" }
pour typed["keep"]
drink overlay = {"first": 1} ^ {"first": 2, "second": 5}
pour overlay["first"]
drink built = collections.dict([["a", 6], ["b", 7]])
pour built["b"]
glass key(value: String) -> String { return value }
drink grouped = collections.group_by(key, ["blue", "blue", "red"])
pour length(grouped["blue"])
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="type refused\n4\n2\n7\n2\n",
    )


def test_toml_validation_preserves_the_host_numeric_conversion():
    parser = STDLIB_MODULES["thirst::toml"]()["parse"]
    assert parser("value = 1.25", parse_float=Decimal) == {"value": Decimal("1.25")}


@pytest.mark.parametrize(
    ("namespace", "header", "entry", "separator", "footer"),
    [
        ("thirst::json", '{"outer":{', '"k{index}":0', ",", "}}"),
        ("thirst::yaml", "", "k{index}: 0", "\n", "\n"),
        ("thirst::toml", "[[outer]]\n", "k{index} = 0", "\n", "\n"),
    ],
)
def test_reference_decoders_reject_oversized_tables(
    namespace, header, entry, separator, footer
):
    with StringIO() as document:
        document.write(header)
        for index in range(MAX_DICTIONARY_ENTRIES + 1):
            if index:
                document.write(separator)
            document.write(entry.format(index=index))
        document.write(footer)
        source = document.getvalue()

    parser = STDLIB_MODULES[namespace]()["parse"]
    if namespace == "thirst::json":
        # The portable input ceiling binds before this many entries fit.
        with pytest.raises(ValueError, match="byte limit"):
            parser(source)
        # Exercise the actual object hook independently of that earlier guard.
        with pytest.raises(ValueError, match="Dictionary entry limit exceeded"):
            json.loads(source, object_pairs_hook=_unique_json_object)
    elif namespace == "thirst::toml":
        # The guest byte cap now binds before a million entries can fit.
        with pytest.raises(ValueError, match="byte limit"):
            parser(source)
        with pytest.raises(ValueError, match="Dictionary entry limit exceeded"):
            toml_codec._measure(tomllib.loads(source), writing=False)
    else:
        assert namespace == "thirst::yaml"
        with pytest.raises(ValueError, match="byte limit"):
            parser(source)
        with pytest.raises(ValueError, match="Dictionary entry limit exceeded"):
            _decode_yaml(source)
