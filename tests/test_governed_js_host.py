"""Checks mutable collection semantics and host admission for the Node compiler."""

import json
import shutil
import subprocess
from itertools import product

import pytest

from utf.thirsty_lang import cli, js_host


def run_node_probe(tmp_path, probe):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for executable JS validation")
    result = subprocess.run(
        [node, "--input-type=commonjs", "-"],
        input=cli._JS_PRIMITIVES + js_host._NODE_HOST + js_host.NODE_STDLIB + probe,
        text=True,
        encoding="utf-8",
        capture_output=True,
        cwd=tmp_path,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr


def test_collection_callbacks_share_the_call_depth_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("THIRSTY_JS_MAX_CALL_DEPTH", "1")
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const collections = __collections();
const identity = value => value;
const map = collections.get('map'), sort = collections.get('sort');
assert.throws(() => __call(map, [identity, [1n]], '1:1'), /call depth limit exceeded at collection callback/);
assert.throws(() => __call(sort, [[1n], false, identity], '2:1'), /call depth limit exceeded at sort key/);
assert.equal(__call(identity, [2n], '3:1'), 2n);
""",
    )


def test_slice_bounds_match_python_over_lists_and_unicode(tmp_path):
    values = [1, 2, 3, 4, 5]
    text = "\U0001f30ae\u0301Z\U00010437"
    huge = 10**80
    endpoints = [None, -huge, -6, -5, -1, 0, 1, 4, 5, 6, huge]
    strides = [None, -huge, -3, -1, 1, 3, huge]
    cases = []
    for start, stop, step in product(endpoints, endpoints, strides):
        wanted = slice(start, stop, step)
        wire_bounds = [None if n is None else str(n) for n in (start, stop, step)]
        cases.append([wire_bounds, values[wanted], text[wanted]])
    run_node_probe(
        tmp_path,
        f"const values = {json.dumps(values)}, text = {json.dumps(text)};\n"
        f"const cases = {json.dumps(cases)};\n"
        + r"""
const assert = require('node:assert/strict');
for (const [indices, wantedList, wantedText] of cases) {
  const bounds = indices.map(value => value === null ? null : BigInt(value));
  const label = JSON.stringify(indices);
  assert.deepEqual(__slice(values, ...bounds, '2:1'), wantedList, label);
  assert.equal(__slice(text, ...bounds, '2:1'), wantedText, label);
  assert.deepEqual(__slice([], ...bounds, '2:1'), [], label);
  assert.equal(__slice('', ...bounds, '2:1'), '', label);
}
""",
    )


def test_slice_bounds_and_copy_work_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", "3")
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
assert.throws(() => __slice([], null, null, 0n, '2:1'), /slice step cannot be zero/);
assert.throws(() => __slice([], true, null, null, '3:1'), /slice start must be an Int/);
assert.throws(() => __slice([], null, 2, null, '4:1'), /slice stop must be an Int/);
assert.throws(() => __slice(new Map(), null, null, null, '5:1'), {
  name: 'TypeError', message: '5:1: slicing requires a list, string, tuple, bytes, or Range',
});
assert.throws(() => __slice([1n, 2n, 3n, 4n], null, null, 1n, '6:1'), /step limit exceeded/);
__steps = 0n;
assert.throws(() => __slice('long', 0n, 0n, null, '7:1'), /step limit exceeded/);
""",
    )


def test_immutable_sequences_keep_kind_aliases_and_bounds(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const collections = __collections();
const tuple = collections.get('tuple'), bytes = collections.get('bytes');
const toList = collections.get('to_list'), kind = collections.get('kind');
const child = __bindCollection([7n], ['Reservoir', 'Int'], '2:1');
const source = [1n, child];
const value = tuple(source);
source[0] = 2n;
const reversed = __slice(value, null, null, -1n, '3:1');
assert.equal(kind(reversed), 'tuple');
assert.equal(__get(reversed, 0n, '4:1'), child);
assert.equal(__get(reversed, -1n, '5:1'), 1n);
assert.throws(() => __set(2n, reversed, -1n, '6:1'), /indexed assignment/);
assert.throws(() => __set('wrong', child, 0n, '7:1'), /requires Int/);
assert.throws(() => __member(value, 'items', '8:1'), /requires a dictionary/);
const copied = toList(reversed);
copied[1] = 2n;
assert.equal(__get(reversed, -1n, '9:1'), 1n);

const payload = bytes([0n, 255n, 65n]);
assert.deepEqual(Array.from(__iterate(payload, '10:1')), [0n, 255n, 65n]);
assert.deepEqual(toList(__slice(payload, 10n ** 40n, -(10n ** 40n), -2n, '11:1')), [65n, 0n]);
assert.equal(__length(payload), 3n);
assert.equal(kind(__slice(payload, 0n, 0n, null, '12:1')), 'bytes');
assert.equal(__truth(bytes()), false);
assert.equal(__truth(tuple()), false);
assert.equal(__binary('==', bytes([1n, 2n]), bytes([1n, 2n])), true);
assert.equal(__binary('==', bytes([1n, 2n]), tuple([1n, 2n])), false);
assert.equal(__binary('==', tuple([1n]), [1n]), false);
assert.equal(__binary('<', tuple([1n, 9n]), tuple([2n])), true);
assert.equal(__binary('<', bytes([1n]), bytes([1n, 0n])), true);
assert.deepEqual(toList(__binary('+', bytes([65n]), bytes([66n]))), [65n, 66n]);
assert.deepEqual(toList(__binary('*', 2n, tuple([1n, 2n]))), [1n, 2n, 1n, 2n]);
assert.deepEqual(toList(__binary('*', bytes(), __sequenceIndexMax)), []);
assert.deepEqual(toList(__binary('*', tuple([1n]), -__sequenceIndexMax - 1n)), []);
for (const value of [bytes(), bytes([1n]), tuple(), tuple([1n])]) {
  for (const count of [__sequenceIndexMax + 1n, -__sequenceIndexMax - 2n]) {
    assert.throws(() => __binary('*', value, count), /index-sized Int/);
    assert.throws(() => __binary('*', count, value), /index-sized Int/);
  }
}
assert.throws(() => __binary('+', bytes([1n]), [2n]), /matching sequence kinds/);
assert.throws(() => __binary('*', bytes([1n]), 1000001n), /sequence resource limit exceeded/);
assert.equal(__display(tuple(["it's", [true, 'nested']])), "(\"it's\", [True, 'nested'])");
""",
    )


def test_utf8_and_byte_repr_are_lossless_and_strict(tmp_path):
    wanted = json.dumps(repr(bytes(range(256))))
    run_node_probe(
        tmp_path,
        f"const wanted = {wanted};\n" + r"""
const assert = require('node:assert/strict');
const collections = __collections();
const encode = collections.get('encode_utf8'), decode = collections.get('decode_utf8');
const bytes = collections.get('bytes'), tuple = collections.get('tuple');
const allBytes = Array.from({length: 256}, (_, index) => BigInt(index));
assert.equal(__display(bytes(allBytes)), wanted);
assert.deepEqual(collections.get('to_list')(encode('\ufeffΩ🌊')), [239n, 187n, 191n, 206n, 169n, 240n, 159n, 140n, 138n]);
assert.equal(decode(encode('\ufeffΩ🌊')), '\ufeffΩ🌊');
assert.equal(decode(tuple([239n, 191n, 189n])), '\ufffd');
assert.throws(() => encode('\ud800'), /Invalid Unicode/);
for (const value of [[128n], [192n, 128n], [237n, 160n, 128n], [244n, 144n, 128n, 128n], [226n, 130n]]) {
  assert.throws(() => decode(bytes(value)), /Invalid UTF-8/);
}
for (const value of [-1n, 256n, true, 1, '65']) {
  assert.throws(() => bytes([value]), /integers from 0 to 255/);
}
""",
    )


def test_immutable_sequence_work_consumes_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", "2")
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const collections = __collections();
assert.throws(() => collections.get('tuple')([1n, 2n, 3n]), /step limit exceeded/);
__steps = 0n;
assert.throws(() => collections.get('encode_utf8')('🌊'), /step limit exceeded/);
""",
    )


def test_recovery_distinguishes_guest_values_from_terminal_broker_faults(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const __jsonIntegerDigits = 4300;
function caught(action) {
  try { action(); } catch (error) { return error; }
  assert.fail('Expected a fault');
}
function outcome(status, stdout = '', error = null) {
  return {status, stdout: Buffer.from(stdout), stderr: Buffer.alloc(0), error};
}
const pretend = new Map([['status', 2n], ['executionStop', true]]);
const thrown = caught(() => __raiseGuest(pretend));
assert.equal(__isTerminal(thrown), false);
assert.equal(__caughtValue(thrown), pretend);
const dataFailure = caught(() => __brokerResult('json-parse', true, outcome(__guestOperationFailed)));
assert.equal(__isTerminal(dataFailure), false);
assert.equal(__caughtValue(dataFailure), dataFailure);
for (const status of [1, 2, 124, null]) {
  const fault = caught(() => __brokerResult('json-parse', true, outcome(status)));
  assert.equal(__isTerminal(fault), true);
  assert.equal(fault.status, status === 2 ? 2 : 1);
}
for (const transport of [
  outcome(__guestOperationFailed, 'unexpected bytes'), outcome(0, 'invalid JSON'),
  outcome(0, '["dict",[["same",true],["same",false]]]'),
  outcome(0, '["int","0x10"]'), outcome(0, '{"foreign":"frame"}'),
  outcome(0, 'null', new Error('child launch failed')),
  {...outcome(0), stdout: Buffer.from([34, 255, 34])},
]) {
  assert.equal(__isTerminal(caught(() => __brokerResult('json-parse', true, transport))), true);
}
assert.equal(__isTerminal(caught(() => __brokerResult('bind', false, outcome(__guestOperationFailed)))), true);
assert.equal(__isTerminal(caught(() => __brokerResult('read-file', true, outcome(0, 'null')))), true);
assert.equal(__brokerResult('json-parse', true, outcome(0, '["int","123"]')), 123n);
""",
    )


def test_nominals_are_private_and_compound_record_checks_are_atomic(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const State = __defineEnum('State', 'State@1:1', ['Ready', 'Queued'], '1:1');
const Peer = __defineEnum('State', 'State@2:1', ['Ready'], '2:1');
const ready = __member(State, 'Ready', '3:1');
const peer = __member(Peer, 'Ready', '4:1');
const stateType = ['Nominal', 'State@1:1'];
assert.equal(State('Ready'), ready);
assert.equal(State(ready), ready);
assert.equal(__display(ready), 'State.Ready');
assert.equal(__equal(ready, peer), false);
assert.throws(() => State(peer), /valid State/);
assert.throws(() => __member(State, 'variants', '4:2'), /no variant/);
const Record = __defineStruct('Record', 'Record@5:1', [
  ['states', ['Reservoir', stateType]], ['count', 'Int']
], '5:1');
const a = [ready];
assert.throws(() => Record(a, 'wrong'), /requires Int/);
__set(peer, a, 0n, '6:1');  // Failure attached no check to the alias.
assert.throws(() => Record(a, 2n), /requires State/);
__set(ready, a, 0n, '7:1');
const record = Record(a, 2n);
assert.equal(__member(record, 'states', '8:1'), a);
assert.equal(__equal(record, Record([ready], 2n)), true);
assert.throws(() => __set(peer, a, 0n, '9:1'), /requires State/);
assert.throws(() => __setMember('bad', record, 'count', '10:1'), /requires Int/);
assert.throws(() => __setMember(1n, record, 'unknown', '11:1'), /no field/);
assert.throws(() => __setMember(1n, ready, 'count', '12:1'), /requires a struct/);
assert.equal(__setMember(3n, record, 'count', '13:1'), 3n);
assert.equal(__member(record, 'count', '14:1'), 3n);
assert.throws(() => __member(record, 'schema', '15:1'), /no field/);
""",
    )


def test_failed_write_preserves_alias_and_writable_type(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const xs = [1n];
const alias = __bindCollection(xs, ['Reservoir', 'Int'], '2:1');
assert.equal(alias, xs);
assert.throws(() => __set('no', alias, 0n, '4:1'), /4:1: typed value requires Int/);
assert.deepEqual(xs, [1n]);
assert.throws(() => __bindCollection(alias, ['Reservoir', 'Float'], '5:1'), /incompatible writable contracts/);
__bindCollection(alias, ['Reservoir', 'Any'], '5:1');
assert.throws(() => __set(false, alias, 0n, '6:1'), /requires Int/);
__set(2n, alias, -1n, '7:1');
assert.equal(__get(xs, 0n, '8:1'), 2n);
assert.throws(() => __set(9n, xs, 1n, '9:1'), /bounds/);
assert.throws(() => __get(xs, true, '9:1'), /Int/);
assert.equal(__get('a🌊b', 1n, '10:1'), '🌊');
""",
    )


def test_dictionary_keys_evaluation_and_values(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const order = [];
const note = (label, result) => () => { order.push(label); return result; };
assert.throws(() => __dict([
  [note('key1', 'count'), note('value1', 1n)],
  [note('key2', 'count'), note('value2', 2n)],
], '4:1'), /4:1: duplicate dictionary key/);
assert.deepEqual(order, ['key1', 'value1', 'key2']);
const numeric = __dict([[() => 1n, () => 2n]], '5:1');
assert.equal(__get(numeric, true, '5:1'), 2n);
assert.throws(() => __dict([[() => [1n], () => 2n]], '5:1'), /immutable/);

const rows = __dict([[() => '__proto__', () => 1n]], '6:1');
assert.equal(__get(rows, '__proto__', '7:1'), 1n);
assert.throws(() => __get(rows, 'constructor', '8:1'), /8:1: dictionary key not found/);
__set(2n, rows, 'constructor', '9:1');
const other = new Map([['constructor', 2n], ['__proto__', 1n]]);
assert.equal(__equal(rows, other), true);
assert.equal(__equal(rows, new Map([['missing', 2n], ['__proto__', 1n]])), false);
assert.equal(__truth(new Map()), false);
assert.equal(__truth(rows), true);
assert.equal(__display(rows), '{"__proto__": 1, "constructor": 2}');
""",
    )


def test_recursive_binding_commits_all_or_none_and_tracks_replacement_alias(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const numbers = ['Reservoir', 'Int'];
const contract = ['Dict', numbers];
const counts = [1n];
const mixed = new Map([['counts', counts], ['wrong', ['no']]]);
assert.throws(() => __bindCollection(mixed, contract, '3:1'), /requires Int/);
__set('left unconstrained', counts, 0n, '4:1');
const firstArgument = [1n];
assert.throws(() => __bindValues([[firstArgument, numbers], [['no'], numbers]], '5:1'), /requires Int/);
__set('no partial parameter binding', firstArgument, 0n, '5:1');
const rows = __bindCollection(new Map([['counts', [1n]]]), contract, '6:1');
const replacement = [2n];
__set(replacement, rows, 'counts', '7:1');
assert.equal(__get(rows, 'counts', '8:1'), replacement);
assert.throws(() => __set(false, replacement, 0n, '9:1'), /requires Int/);
assert.throws(() => __set(['bad'], rows, 'counts', '10:1'), /requires Int/);
assert.equal(__get(rows, 'counts', '11:1'), replacement);
assert.deepEqual(replacement, [2n]);
__bindCollection(rows, ['Dict', 'Any'], '12:1');
assert.throws(() => __set(null, rows, 'counts', '13:1'), /requires Reservoir/);
""",
    )


def test_iteration_preserves_live_values_and_rejects_dictionary_growth(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
assert.deepEqual(Array.from(__iterate('a🌊b', '2:1')), ['a', '🌊', 'b']);
assert.throws(() => Array.from(__iterate(7n, '2:1')), /2:1: value is not iterable/);
const values = [1n, 2n];
const list = __iterate(values, '3:1');
assert.equal(list.next().value, 1n);
__set(3n, values, 1n, '4:1');
assert.equal(list.next().value, 3n);
const rows = new Map([['alpha', 1n], ['beta', 2n]]);
const keys = __iterate(rows, '5:1');
assert.equal(keys.next().value, 'alpha');
__set(3n, rows, 'beta', '6:1');
assert.equal(keys.next().value, 'beta');
__set(4n, rows, 'gamma', '7:1');
assert.throws(() => keys.next(), /5:1: dictionary changed size during iteration/);
""",
    )


def test_control_flow_cannot_introduce_top_level_return(tmp_path):
    path = tmp_path / "program.thirsty"
    path.write_text(
        "module report: governed\nthirsty (true) { return 1 }\n",
        encoding="utf-8",
    )
    tree, source = cli._checked_build_source(path)
    with pytest.raises(ValueError, match="rejects top-level return"):
        cli._compile_governed_js(tree, source, "when true => ALLOW")


def test_pure_reads_refuse_transport_before_the_broker(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
__pure = true;
const __inputLimit = 1048576;
__broker = () => assert.fail('pure input entered the broker');
assert.throws(() => __files().get('read_file')('fixture.txt'), /pure module/);
assert.throws(() => __environment().get('get')('THIRSTY_FIXTURE'), /pure module/);
""",
    )


def test_portable_collections_preserve_aliases_and_writable_push(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const collections = __collections();
const row = new Map([['category', 'books']]);
const seen = collections.get('map')(item => item, [row]);
assert.equal(row, seen[0]);
const groups = collections.get('group_by')(item => __member(item, 'category', '2:1'), [row]);
assert.equal(groups.get('books')[0], row);
assert.equal(__member(row, 'constructor', '2:1'), null);
assert.throws(() => __call(__member(row, 'constructor', '2:1'), [], '2:1'), /expected a callable/);
const list = __bindCollection([1n], ['Reservoir', 'Int'], '3:1');
assert.throws(() => __push(list, false), /requires Int/);
assert.deepEqual(list, [1n]);
assert.equal(__push(list, 2n), 2n);
const ordered = collections.get('set')([true, 1n, 1.0, 'a', 'a']);
assert.deepEqual(Array.from(ordered), [true, 'a']);
assert.equal(__length(ordered), 2n);
assert.equal(__equal(ordered, collections.get('set')(['a', 1n])), true);
assert.equal(__length('a🌊b'), 3n);
const sortable = [1n, 2n];
const calls = [];
const sorted = collections.get('sort')(sortable, false, value => {
  calls.push(value);
  if (value === 1n) {
    __set(3n, sortable, 1n, '4:1');
    __push(sortable, 4n);
  }
  return value;
});
assert.deepEqual(calls, [1n, 2n]);
assert.deepEqual(sorted, [1n, 2n]);
assert.deepEqual(sortable, [1n, 3n, 4n]);
""",
    )


def test_json_wire_budget_stops_before_transport_encoding(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const __jsonWireLimit = 1024;
const __jsonIntegerLimit = 10n ** 4300n;
assert.deepEqual(__encodeJson(new Map([['n', 9007199254740993n]])),
  ['dict', [['n', ['int', '9007199254740993']]]]);
assert.throws(() => __encodeJson(Array(10).fill('x'.repeat(50))), /transport limit/);
assert.throws(() => __encodeJson(new Map([['x'.repeat(1024), null]])), /transport limit/);
assert.throws(() => __encodeJson(__jsonIntegerLimit), /digit limit/);
assert.throws(() => __encodeJson(-__jsonIntegerLimit), /digit limit/);
""",
    )


def test_bound_bytes_use_snapshot_of_source_and_policy(tmp_path):
    path = tmp_path / "app.thirsty"
    text = "drink main = 7\n"
    path.write_text(text, encoding="utf-8")
    tree, _ = cli._checked_build_source(path)
    compiled = cli._compile_governed_js(tree, text, "when true => DENY")
    assert compiled != cli._compile_governed_js(tree, text + "\n", "when true => DENY")
    assert compiled != cli._compile_governed_js(tree, text, "when true => ALLOW")
    assert "console.log(" not in compiled
    assert "__broker('write'," not in compiled


def test_foreign_js_and_blank_authority_refused_before_launch(tmp_path):
    artifact = tmp_path / "app.js"
    artifact.write_text("/* foreign */", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        js_host.launch_verified(artifact, "expected code", "reader")
    with pytest.raises(ValueError, match="authority"):
        js_host.launch_verified(artifact, "/* foreign */", " ")


@pytest.mark.parametrize(
    "typ",
    [
        "Dict[Reservoir[Int], Int]",
        "Dict[Tuple[Dict[String, Int]], Int]",
        "Dict[String, Misspelled]",
        "Reservoir[Task[Int]]",
    ],
)
def test_unmodeled_collection_annotations_do_not_disappear(typ):
    with pytest.raises(ValueError, match="does not support annotation"):
        js_host.collection_contract(typ)


def test_pure_output_and_unmediated_import_are_refused(tmp_path):
    path = tmp_path / "program.thirsty"
    for source in (
        'module guard: pure\npour "no"',
        'module guard: pure\nthirsty (false) { pour "no" }',
        'import "thirst::process" as process',
        'import "sibling.thirsty" as sibling',
    ):
        path.write_text(source, encoding="utf-8")
        with pytest.raises((ValueError, SystemExit)):
            tree, text = cli._checked_build_source(path)
            cli._compile_governed_js(tree, text, "when true => ALLOW")
