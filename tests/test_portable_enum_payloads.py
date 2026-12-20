"""Construct, destructure and govern named enum payloads on both hosts."""

import json

import pytest

from tests.test_function_effect_bounds import compile_program, run_both
from tests.test_js_source_modules import launch
from utf.thirsty_lang.cli import _check_source, _parse_source
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.governed_values import NATIVE_MARKER, NATIVE_PROFILE
from utf.thirsty_lang.js_governed import decode_governed_snapshot

DECL = "enum Outcome { Waiting, Ready(quantity: Int, label: String), Failed(reason: String) }\n"
WRITE = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_variant_arity_names_the_member_and_locates_the_whole_call():
    _, errors, _ = _check_source(DECL + "Outcome.Ready(2)")
    assert [(e.code, e.message, e.span) for e in errors] == [
        (
            "E030",
            "Call arity mismatch for Outcome.Ready (expected 2, got 1)",
            (2, 1, 2, 17),
        )
    ]


@pytest.mark.parametrize(
    ("body", "diagnostic"),
    [
        ('Outcome.Ready("wrong", "review")', "Type mismatch"),
        ("enum Bad { Ready(value: Int, value: Bool) }", "duplicate field"),
        ("enum Bad { Ready() }", "requires at least one field"),
        (
            "match (Outcome.Waiting) as Outcome { case Waiting {} case Ready(q) {} case Failed {} }",
            "Wrong number",
        ),
        (
            "match (Outcome.Waiting) as Outcome { case Waiting {} case Ready(x, x) {} case Failed {} }",
            "Duplicate payload",
        ),
        (
            "glass convert(item: Outcome) -> Int { match (item) as Outcome {"
            " case Waiting { return 0 } case Ready(n, text) { return text } case Failed { return 0 } } }",
            "String",
        ),
    ],
)
def test_payload_type_and_pattern_diagnostics(body, diagnostic):
    _, errors, _ = _check_source(DECL + body)
    assert any(diagnostic.lower() in error.message.lower() for error in errors), errors


def test_payload_constructor_and_case_bindings_on_both_hosts(tmp_path):
    source = (
        DECL
        + """glass render(value: Outcome) -> String {
    match (value) as Outcome {
        case Waiting { return "waiting" }
        case Ready(quantity, title) {
            pour quantity
            return title
        }
        case Failed(message) { return message }
    }
}
drink label = "outside"
drink factory: Callable[Int, String, Outcome] = Outcome.Ready
drink accepted: Outcome = Outcome.Ready(label: "packed", quantity: 7)
drink alias = accepted
pour accepted == alias
pour accepted == factory(7, "packed")
pour render(accepted)
pour render(Outcome("Waiting"))
pour render(Outcome.Failed(reason: "deferred"))
pour label
"""
    )
    ast, errors, _ = _parse_source(source)
    assert not errors
    formatted = format_program(ast)
    parsed, errors, _ = _parse_source(formatted)
    assert not errors
    assert format_program(parsed) == formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted, WRITE + DENY),
        output="True\nFalse\n7\npacked\nwaiting\ndeferred\noutside\n",
    )


def test_dynamic_factory_patterns_and_aliases_fail_closed(tmp_path):
    source = (
        DECL
        + """enum Other { Waiting, Ready(quantity: Int, label: String), Failed(reason: String) }
drink wrong: Any = "not an Int"
drink layout: Any = Outcome
drink outcome: Any = Outcome.Ready(1, "valid")
drink foreign: Any = Other.Ready(1, "valid")
spillage { Outcome.Ready(wrong, "bad"); pour "bad constructor" }
error { pour "argument refused" }
spillage {
    match (outcome) as layout {
        case Waiting { pour "bad match" }
        case Ready(q, title) { pour "bad match" }
        case Failed(missing, extra) { pour "bad match" }
    }
} error { pour "unselected arity refused" }
spillage {
    match (foreign) as Outcome { case Waiting {} case Ready {} case Failed {} }
    pour "foreign accepted"
} error { pour "foreign refused" }
spillage { outcome.quantity = 9; pour "mutation accepted" }
error { pour "mutation refused" }
glass* values(value: Outcome) -> Unfold[Int] {
    match (value) as Outcome {
        case Waiting {}
        case Ready(quantity, text) { yield quantity; yield quantity + 1 }
        case Failed {}
    }
}
refill (value in values(outcome)) { pour value }
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, WRITE + DENY),
        output="argument refused\nunselected arity refused\nforeign refused\nmutation refused\n1\n2\n",
    )


@pytest.mark.parametrize(("qty", "code"), [(4, 0), (3, 2)])
def test_policy_uses_exact_named_variant_fields(tmp_path, qty, code):
    source = (
        DECL
        + """glass examine(outcome: Outcome) -> Int requires true ensures result == 42 {
    return 42
}
"""
        + f'examine(Outcome.Ready({qty}, "checked"))\n'
    )
    policy = (
        'when action == "examine" and outcome.variant == "Ready" and '
        "outcome.fields.quantity == 4 => ALLOW\n"
        "when true => DENY\n"
    )
    reference, artifact, rules = compile_program(tmp_path, source, policy)
    for host, entry in (("run", reference), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            rules,
            "--authority",
            "enum-reviewer",
            code=code,
            output="",
            error="denied" if code else None,
        )


def test_recursive_payload_types_and_nested_write_contracts(tmp_path):
    source = """enum Tree { Leaf(items: Reservoir[Int]), Pair(left: Tree, right: Tree) }
glass first(value: Tree) -> Int {
    match (value) as Tree {
        case Leaf(items) { return items[0] }
        case Pair(left, right) { return first(left) }
    }
}
drink shared: Any = [11]
drink leaf: Tree = Tree.Leaf(shared)
drink tree: Tree = Tree.Pair(leaf, Tree.Leaf([12]))
spillage { shared[0] = "wrong"; pour "write accepted" }
error { pour "write refused" }
pour first(tree)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, WRITE + DENY),
        output="write refused\n11\n",
    )


def test_wire_snapshot_cannot_grow_a_variant_field_through_dotted_paths():
    payload = {
        NATIVE_MARKER: {
            "profile": NATIVE_PROFILE,
            "kind": "enum_payload",
            "name": "Outcome",
            "scope_id": "0" * 32,
            "declaration_id": "1",
        },
        "variant": "Ready",
        "field_names": ["quantity"],
        "fields": {"quantity": 4},
    }
    wire = {"event": payload}
    assert decode_governed_snapshot(json.dumps(wire)) == wire
    with pytest.raises(ValueError, match="enum payload fields"):
        decode_governed_snapshot(json.dumps({**wire, "event.fields.forged": True}))
    with pytest.raises(ValueError, match="enum payload fields"):
        decode_governed_snapshot(
            json.dumps({"event": {**payload, "field_names": ["other"]}})
        )
