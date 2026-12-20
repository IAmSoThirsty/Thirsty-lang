"""Per-call parameter defaults preserve binding, typing and entry boundaries."""

import json
import shutil

import pytest

from utf.thirsty_lang import cli
from utf.thirsty_lang.formatter import format_program

from .test_js_source_modules import launch, write

ALLOW = "when true => ALLOW\n"


def test_default_syntax_and_static_binding_preserve_omission_rules():
    source = (
        'glass label(prefix: String, item: String = prefix + " daily") -> String { return item }\n'
        'label(prefix: "report")\n'
    )
    ast, errors, _ = cli._check_source(source)
    assert not errors
    formatted = format_program(ast)
    assert 'item: String = prefix + " daily"' in formatted
    _, errors, _ = cli._check_source(formatted)
    assert not errors


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("glass f(a: Int = 1, b: Int) { return b }", "required parameter follows"),
        ("glass f(a: Int = 1, b: Int = f()) { return a }", "without calls"),
        ("glass f(a: Int = 1, b: Int = (a = 2)) { return b }", "without calls"),
        ('glass f(a: Int = "bad") { return a }', "int"),
        ("fountain Box { glass inspect(self = none) { return 1 } }", "receiver cannot"),
        (
            "fountain Box { glass init(self, value = this.field) { return 1 } }",
            "receiver is unavailable",
        ),
        (
            "fountain Box { glass init(self, value = self.field) { return 1 } }",
            "receiver is unavailable",
        ),
        ("glass f(a: Int = b, b: Int = 2) { return a }", "unknown identifier"),
        (
            "glass f(a: Int, b: Int = 2) { return b }\nf(b: 9)",
            "missing required argument",
        ),
    ],
)
def test_invalid_defaults_and_calls_are_diagnosed(source, message):
    _, errors, _ = cli._check_source(source)
    assert any(message in item.message.lower() for item in errors)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "glass f(a: Int, b: Int = 2) { return b }\nf(1, 2, 3)",
            "Call arity mismatch for f (expected 1 to 2, got 3)",
        ),
        (
            "glass f(a: Int = 1) { return a }\nglass g(a: Int) { return a }\n"
            "drink chosen = f or g\nchosen()",
            "Call arity mismatch for chosen (expected 1, got 0)",
        ),
    ],
)
def test_invalid_arity_with_defaults_reports_retained_bounds(source, expected):
    _, errors, _ = cli._check_source(source)
    assert [(e.code, e.message) for e in errors] == [("E030", expected)]


def run_both(root, program, output, *, code=0, error=None):
    if shutil.which("node") is None:
        pytest.skip("Node required for default verification")
    source = write(root / "defaults.thirsty", program)
    policy = write(root / "policy.tarl", ALLOW)
    launch(root, "build", source, "--policy", policy)
    for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            output=output,
            code=code,
            error=error,
        )
    return source


def test_lexical_and_earlier_parameter_values_and_named_gaps(tmp_path):
    source = run_both(
        tmp_path,
        "drink later = 8\n"
        "glass calc(first: Int = later, later: Int = 2, third: Int = first + later)"
        " -> Int effects [] { return third }\n"
        "drink alias = calc\n"
        "pour alias()\n"
        "pour alias(later: 6)\n"
        "pour alias(3, third: 77)\n"
        "pour alias(first: 0, later: 1)\n",
        "10\n14\n77\n1\n",
    )
    manifest = json.loads(
        source.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["functions"][0]["defaulted_parameters"] == [
        "first",
        "later",
        "third",
    ]


def test_fresh_collections_and_lazy_defaults_preserve_explicit_values(tmp_path):
    run_both(
        tmp_path,
        "glass fill(items: Reservoir[Int] = []) -> Int { push(items, 1); return length(items) }\n"
        "glass risky(a: Float = 1 / 0) -> Float { return a }\n"
        'glass nickname(text: Any = "default") { return text }\n'
        "pour fill()\n"
        "pour fill()\n"
        "pour fill(items: [8])\n"
        "pour risky(a: 3)\n"
        'spillage { risky() } error { pour "evaluated only on omission" }\n'
        'thirsty (nickname(none) == none) { pour "explicit absence" }\n',
        "1\n1\n2\n3\nevaluated only on omission\nexplicit absence\n",
    )


def test_invalid_default_rejects_all_bindings_before_body(tmp_path):
    run_both(
        tmp_path,
        'drink wrong: Any = ["text"]\n'
        "drink supplied: Any = [1]\n"
        'glass enter(first: Reservoir[Int], second: Reservoir[Int] = wrong) { pour "body" }\n'
        'spillage { enter(supplied) } error { pour "default rejected" }\n'
        'supplied[0] = "still free"\n'
        "pour supplied[0]\n",
        "default rejected\nstill free\n",
    )


def test_missing_required_named_target_precedes_defaults_and_body(tmp_path):
    run_both(
        tmp_path,
        'glass report(required: Int, bogus: Float = 1 / 0, label: String = "a") { pour "body" }\n'
        "drink dynamic: Any = report\n"
        'dynamic(label: "value")\n',
        "",
        code=1,
        error="missing required argument 'required'",
    )


def test_defaults_bind_imported_functions_through_alias(tmp_path):
    write(
        tmp_path / "library.thirsty",
        "drink bonus = 4\nglass combine(x: Int, y: Int = x + bonus) -> Int { return y }\n",
    )
    run_both(
        tmp_path,
        'import "library.thirsty" as utility\n'
        "drink alias: Any = utility.combine\n"
        "pour alias(x: 6)\n",
        "10\n",
    )


def test_reference_defaults_bind_fountains_contracts_morphs_lambdas_and_cascade(
    tmp_path,
):
    source = write(
        tmp_path / "reference.thirsty",
        "module reference: governed\n"
        "fountain Box { value = 0\n"
        "    glass init(self, start: Int = 3) { this.value = start }\n"
        "    glass amount(self, step: Int = this.value + 1) { return step }\n"
        "}\n"
        "glass approved(limit: Int = 7) -> Int requires limit > 0 { return limit }\n"
        "morph tweak(amount: Int = 9) { return amount }\n"
        "drink twice = glass(amount: Int = 5) { return amount * 2 }\n"
        "drink box = new Box()\n"
        "pour box.amount()\n"
        "pour cascade approved()\n"
        "pour tweak()\n"
        "pour twice()\n",
    )
    policy = write(tmp_path / "policy.tarl", ALLOW)
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--authority",
        "example",
        output="4\n7\n9\n10\n",
    )


def test_fountain_defaults_read_defining_scope_before_field_shadow(tmp_path):
    source = write(
        tmp_path / "reference.thirsty",
        "drink initial = 10\n"
        'fountain Box { initial: String = "field"\n'
        "    stored: Int = 0\n"
        "    glass init(self, value: Int = initial) { this.stored = value }\n"
        "    glass read(self, value: Int = initial, pair: Int = value + value) { return this.stored + pair }\n"
        "}\n"
        "drink box = new Box()\n"
        "pour box.read()\n",
    )
    policy = write(tmp_path / "policy.tarl", ALLOW)
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--authority",
        "example",
        output="30\n",
    )


@pytest.mark.parametrize("target", ["js", "llvm-ir"])
def test_unsupported_backends_refuse_even_unused_defaults(tmp_path, target):
    source = write(
        tmp_path / "defaults.thirsty",
        "glass unused(value: Int = 8) -> Int { return value }\ndrink main = 7\n",
    )
    launch(
        tmp_path,
        "build",
        source,
        "--target",
        target,
        "--allow-governance-loss",
        code=1,
        output="",
        error="parameter defaults",
    )
