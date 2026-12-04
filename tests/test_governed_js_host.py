"""Checks mutable collection semantics and host admission for the Node compiler."""

import shutil
import subprocess

import pytest

from utf.thirsty_lang import cli, js_host


def run_node_probe(tmp_path, probe):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for executable JS validation")
    result = subprocess.run(
        [node, "--input-type=commonjs", "-"],
        input=cli._JS_PRIMITIVES + js_host._NODE_HOST + probe,
        text=True,
        encoding="utf-8",
        capture_output=True,
        cwd=tmp_path,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr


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
assert.throws(() => __dict([[() => 1n, () => 2n]], '5:1'), /key requires String/);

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


def test_bound_bytes_use_snapshot_of_source_and_policy(tmp_path):
    path = tmp_path / "app.thirsty"
    text = "drink main = 7\n"
    path.write_text(text, encoding="utf-8")
    tree, _ = cli._checked_build_source(path)
    compiled = cli._compile_governed_js(tree, text, "when true => DENY")
    assert compiled != cli._compile_governed_js(tree, text + "\n", "when true => DENY")
    assert compiled != cli._compile_governed_js(tree, text, "when true => ALLOW")
    assert "console.log(" not in compiled
    assert "__broker('write'," in compiled


def test_foreign_js_and_blank_authority_refused_before_launch(tmp_path):
    artifact = tmp_path / "app.js"
    artifact.write_text("/* foreign */", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        js_host.launch_verified(artifact, "expected code", "reader")
    with pytest.raises(ValueError, match="authority"):
        js_host.launch_verified(artifact, "/* foreign */", " ")


@pytest.mark.parametrize(
    "typ", ["Dict[Int, Int]", "Dict[String, Misspelled]", "Reservoir[Task[Int]]"]
)
def test_unmodeled_collection_annotations_do_not_disappear(typ):
    with pytest.raises(ValueError, match="does not support annotation"):
        js_host.collection_contract(typ)


def test_pure_output_and_unmediated_import_are_refused(tmp_path):
    path = tmp_path / "program.thirsty"
    for source in (
        'module guard: pure\npour "no"',
        'module guard: pure\nthirsty (false) { pour "no" }',
        'import "thirst::fs" as fs',
    ):
        path.write_text(source, encoding="utf-8")
        with pytest.raises((ValueError, SystemExit)):
            tree, text = cli._checked_build_source(path)
            cli._compile_governed_js(tree, text, "when true => ALLOW")
