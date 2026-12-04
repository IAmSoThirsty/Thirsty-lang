"""Dictionary comprehensions retain the ordinary dictionary key and effect rules."""

from dataclasses import asdict

import pytest

from utf.thirsty_lang.formatter import format_program

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write


def test_dictionary_comprehension_evaluation_order_and_widening(tmp_path):
    source = """glass labels() -> Reservoir[String] { pour "source"; return ["z", "skip", "a"] }
glass keep(key: String) -> Bool { pour key; return key != "skip" }
glass select_key(key: String) -> String { pour "key"; return key }
glass select_value(key: String) -> Int { pour "value"; return 1 }
drink entries: Dict[String, Float] = {
    select_key(label): select_value(label) for label in labels() thirsty keep(label)
}
entries["z"] = 2.5
for label in entries { pour label; pour entries[label] }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="source\nz\nkey\nvalue\nskip\na\nkey\nvalue\nz\n2.5\na\n1\n",
    )


def test_duplicate_key_skips_its_value_and_preserves_the_destination(tmp_path):
    source = """glass value(n: Int) -> Int { pour n; return n }
drink mut entries: Dict[String, Int] = {"kept": 9}
spillage { entries = {"same": value(n) for n in [1, 2]} }
error { pour "duplicate" }
pour entries["kept"]
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="1\nduplicate\n9\n")


def test_invalid_key_skips_value_effects(tmp_path):
    source = """glass value() -> Int { pour "unexpected"; return 1 }
drink unhashable: Any = [1]
spillage { drink entries = {unhashable: value() for unused in [1]} }
error { pour "invalid" }
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="invalid\n")


def test_both_comprehension_forms_can_nest_and_keep_distinct_closures(tmp_path):
    source = """drink label = ["a", "b"]
drink labels = [label for label in label]
drink jobs = {label: glass() -> String {
    return label
} for label in labels}
drink nested = {label: [label + suffix for suffix in ["1", "2"]] for label in labels}
pour jobs["a"]()
pour jobs["b"]()
pour nested["b"][1]
pour label[0]
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="a\nb\nb2\na\n")


def test_dictionary_projection_infers_a_filtered_result_value(tmp_path):
    source = """glass selected(rows: Reservoir[Result[String, String]]) -> Dict[String, String] {
    return {row.value: row.value for row in rows thirsty row.is_ok}
}
drink valid = selected([result ok("a"), result err("skip")])
for member in valid { pour member; pour valid[member] }
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="a\na\n")


def test_defaults_can_build_dictionaries_with_an_iteration_binding(tmp_path):
    source = """glass make(prefix: String, entries: Dict[String, Int] = {prefix + key: 7 for key in ["a"]}, key: String = "outside") -> Int {
    return entries["row-a"]
}
pour make("row-")
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="7\n")


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ('drink entries = {"key": n for n in 3}', "E025"),
        ('drink entries = {"key": n for n in [1] thirsty n}', "E024"),
        ('drink entries = {"key": n for n in [1]}\npour n', "E011"),
        ('drink entries = {"key": n for n in [1] thirsty}', "E901"),
        ('glass bad(x = {"key": length(n) for n in [[1]]}) {}', "E901"),
    ],
)
def test_dictionary_comprehension_diagnostics(source, code):
    assert any(error.code == code for error in check(source))


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            '({label: [label + suffix for suffix in ["1"]] for label in ["a"]})',
            '({label: [label + suffix for suffix in ["1"]] for label in ["a"]})',
        ),
        (
            '({key: 4 for key in ["a"]})["a"]',
            '({key: 4 for key in ["a"]}["a"])',
        ),
        (
            '({key: 4 for key in ["a"]}).a',
            '({key: 4 for key in ["a"]}.a)',
        ),
        (
            '({key: 4 for key in ["a"]})["a"] + 1',
            '({key: 4 for key in ["a"]}["a"] + 1)',
        ),
        (
            '({key: 4 for key in ["a"]})["a"] = 5',
            '({key: 4 for key in ["a"]}["a"]) = 5',
        ),
        ('({"a": 4})["a"]', '({"a": 4}["a"])'),
    ],
)
def test_formatter_preserves_dictionary_at_statement_start(source, expected):
    original = parse(source)
    formatted = format_program(original)
    reparsed = parse(formatted)

    def without_spans(fields):
        return {name: value for name, value in fields if name != "span"}

    assert asdict(reparsed, dict_factory=without_spans) == asdict(
        original, dict_factory=without_spans
    )
    assert formatted == expected
    assert format_program(reparsed) == formatted


@pytest.mark.parametrize("entry", ['blocked("a"): n', '"a": blocked(n)'])
def test_key_and_value_effect_denials_remain_terminal(tmp_path, entry):
    source = f"""import "thirst::env" as env
glass blocked(value) {{ env.get("THIRSTY_DICT_COMP_FIXTURE"); return value }}
spillage {{ drink result = {{{entry} for n in [1]}} }}
error {{ pour "caught" }}
pour "continued"
"""
    rules = (
        'when action == "import" and target == "thirst::env" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n"
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, rules),
        code=2,
        output="",
        error="governance denied",
    )


def test_filtered_dictionary_iterations_consume_budget(tmp_path):
    text = "x" * 200
    source = f'drink ignored = {{char: 0 for char in "{text}" thirsty false}}\npour "unexpected"'
    path, artifact, policy = compile_program(tmp_path, source)
    for command, entry in (("run", path), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            36,
            code=1,
            output="",
            error="step limit exceeded",
        )


def test_reference_keeps_native_numeric_key_equality(tmp_path):
    source = write(
        tmp_path / "program.thirsty",
        """glass value(n) { pour "value"; return n }
spillage { drink entries = {key: value(key) for key in [1, true]} }
error { pour "duplicate" }
""",
    )
    policy = write(tmp_path / "stdout.tarl", "when true => ALLOW\n")
    launch(tmp_path, "run", source, "--policy", policy, output="value\nduplicate\n")
