"""Branch facts refine stable optional and Result values without changing execution."""

import shutil

import pytest

from utf.thirsty_lang import cli

from .test_js_source_modules import launch, write

ALLOW = "when true => ALLOW\n"


def check(source: str):
    _, errors, _ = cli._check_source(source)
    return errors


def run_both(root, text, output, *, policy_text=ALLOW, code=0, error=None):
    if shutil.which("node") is None:
        pytest.skip("Node required for branch-narrowing verification")
    source = write(root / "flow.thirsty", text)
    policy = write(root / "policy.tarl", policy_text)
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


def test_optional_snapshots_elseif_short_circuit_and_loop(tmp_path):
    run_both(
        tmp_path,
        """glass score(maybe: Quenched[Int]) -> Int {
    drink value = condense maybe
    thirsty (none == value) {
        return -1
    } hydrated thirsty (value > 0) {
        return value + 1
    } hydrated {
        return value
    }
}
glass first(maybe: Quenched[Int]) -> Int {
    drink value = condense maybe
    refill (value != none and value > 0) { return value }
    return -1
}
glass fallback(maybe: Quenched[Int]) -> Bool {
    drink value = condense maybe
    return value == none or value > 0
}
pour score(quenched(4))
pour score(quenched())
pour score(quenched(0))
pour first(quenched(7))
pour first(quenched())
thirsty (fallback(quenched())) { pour "empty path" }
thirsty (not fallback(quenched(0))) { pour "zero is present" }
""",
        "5\n-1\n0\n7\n-1\nempty path\nzero is present\n",
    )


def test_result_payloads_and_guaranteed_facts_across_or_paths(tmp_path):
    run_both(
        tmp_path,
        """glass render(response: Result[Int, String], option: Bool) -> Int {
    thirsty ((response.is_ok and option) or (not option and response.is_ok)) {
        drink exact: Int = response.value
        return exact + 1
    }
    thirsty (response.is_ok == false and response.error != "") {
        drink problem: String = response.error
        pour problem
    }
    thirsty (not response.is_err) {
        return response.value
    }
    return 0
}
pour render(result ok(4), false)
pour render(result ok(7), true)
pour render(result err("absent"), false)
""",
        "5\n8\nabsent\n0\n",
    )


@pytest.mark.parametrize(
    "tail",
    [
        "thirsty (saved != none or other) { drink unsafe: Int = saved }",
        "thirsty (saved != none) { drink ok: Int = saved }\ndrink unsafe: Int = saved",
        'thirsty (saved != none) { drink saved = "shadow"; drink unsafe: Int = saved }',
        "drink mut copy = saved\nthirsty (copy != none) { drink unsafe: Int = copy }",
        "thirsty ((condense box) != none) { box.value = none; drink unsafe: Int = condense box }",
    ],
)
def test_non_guaranteed_or_unstable_presence_does_not_narrow(tail):
    prefix = "drink box: Quenched[Int] = quenched(5)\ndrink saved = condense box\ndrink other = true\n"
    errors = check(prefix + tail)
    assert any(item.code == "E021" for item in errors), errors
    assert not any(item.code == "E010" for item in errors), errors


@pytest.mark.parametrize(
    ("declaration", "call"),
    [
        ("glass read() -> Int { return saved }", "read()"),
        (
            "glass read() -> Int {\n        thirsty (saved != none) { return saved }\n"
            "        return 0\n    }",
            "read()",
        ),
        (
            "glass read() -> Int {\n        drink copy = saved\n"
            "        thirsty (copy != none) { return copy }\n        return 0\n    }",
            "read()",
        ),
        ("glass read(value: Int = saved) { return value }", "read()"),
        (
            "drink read = glass() { drink exact: Int = saved; return exact }",
            "read()",
        ),
        ("fountain Box { exact: Int = saved }", "new Box()"),
        (
            "fountain Box { glass read(self, value: Int = saved) { return value } }",
            "new Box()",
        ),
    ],
)
def test_deferred_code_rejects_a_binding_that_can_change(declaration, call):
    errors = check(
        "drink box: Quenched[Int] = quenched(5)\n"
        "drink saved = condense box\n"
        "thirsty (saved != none) {\n"
        f"    {declaration}\n"
        '    drink saved = "shadow"\n'
        f"    {call}\n"
        "}\n"
    )
    assert any(item.code == "E013" and "'saved'" in item.message for item in errors)
    assert all(item.code != "E901" for item in errors), errors


def test_deferred_code_cannot_narrow_a_captured_result():
    errors = check(
        "drink saved: Result[Int, String] = result ok(5)\n"
        "thirsty (saved.is_ok) {\n"
        "    glass read() -> Int { return saved.value }\n"
        "    glass guarded() -> Int {\n"
        "        thirsty (saved.is_ok) { return saved.value }\n"
        "        return 0\n"
        "    }\n"
        '    drink saved: Result[String, Int] = result ok("shadow")\n'
        "    read()\n"
        "    guarded()\n"
        "}\n"
    )
    assert any(item.code == "E013" and "'saved'" in item.message for item in errors)
    assert all(item.code != "E901" for item in errors), errors


@pytest.mark.parametrize(
    "declaration",
    [
        'glass captured() { return saved }\nimport "other.thirsty" as saved',
        'glass captured() { return saved }\nglass saved() { return "shadow" }',
        "glass captured() { return new saved() }\nfountain saved {}",
        'glass captured() { saved = none }\ndrink mut saved = "shadow"',
    ],
)
def test_pending_captures_account_for_binding_forms(declaration):
    errors = check(
        "drink mut saved = 5\n"
        "thirsty (true) {\n"
        f"    {declaration}\n"
        "    captured()\n"
        "}\n"
    )
    assert any(item.code == "E013" and "'saved'" in item.message for item in errors)
    assert all(item.code != "E901" for item in errors), errors


def test_governed_result_binding_cannot_change_an_escaped_capture():
    errors = check(
        "module captures: governed\n"
        'drink box: Quenched[String] = quenched("outer")\n'
        "drink result = condense box\n"
        "drink escaped: Reservoir[Any] = []\n"
        "glass make() -> Int requires true {\n"
        "    glass read() -> String {\n"
        "        drink copy = result\n"
        "        thirsty (copy != none) { return copy }\n"
        '        return ""\n'
        "    }\n"
        "    push(escaped, read)\n"
        "    return 7\n"
        "}\n"
        "make()\n"
        "pour escaped[0]()\n"
    )
    capture_errors = [item for item in errors if item.code == "E013"]
    assert len(capture_errors) == 1 and "'result'" in capture_errors[0].message, errors
    assert all(item.code != "E901" for item in errors), errors


@pytest.mark.parametrize(
    "declaration",
    [
        "glass read(values: Reservoir[Alias]) -> Int { return values[0].value }",
        "glass read() -> Reservoir[Alias] { return [] }",
        "glass read() { drink values: Reservoir[Alias] = []; return values }",
        "glass read(values: Reservoir[Alias]) requires true { return values }",
        "drink read = glass(values: Reservoir[Alias]) { return values }",
        "drink read = glass() -> Reservoir[Alias] { return [] }",
        "morph read(values: Reservoir[Alias]) { return values }",
        "struct Box { values: Reservoir[Alias] }",
        "struct Box { value: Alias }",
        "fountain Box { values: Reservoir[Alias] = [] }",
        "fountain Box { glass read(self, values: Reservoir[Alias]) { return values } }",
    ],
)
def test_delayed_type_annotations_cannot_capture_a_replaced_alias(declaration):
    errors = check(
        "module captures: governed\n"
        "struct Original { value: Int }\n"
        "struct Replacement { value: String }\n"
        "drink Alias = Original\n"
        "thirsty (true) {\n"
        f"    {declaration}\n"
        "    drink Alias = Replacement\n"
        "}\n"
    )
    assert any(item.code == "E013" and "'Alias'" in item.message for item in errors)
    assert all(item.code != "E901" for item in errors), errors


def test_fountain_fields_do_not_mask_the_lexical_type_of_a_bare_name(tmp_path):
    source = """drink value: Quenched[String] = quenched("outer")
fountain Box {
    value: Quenched[Int] = quenched(1)
    glass read() -> String {
        drink snapshot = condense value
        thirsty (snapshot != none) { return snapshot }
        return ""
    }
}
pour (new Box()).read()
"""
    integer_version = source.replace("read() -> String", "read() -> Int").replace(
        'return ""', "return 0"
    )
    errors = check(integer_version)
    assert [item.code for item in errors] == ["E023"], errors
    assert errors[0].span[0] == 6, errors

    path = write(tmp_path / "fountain.thirsty", source)
    policy = write(tmp_path / "policy.tarl", ALLOW)
    launch(
        tmp_path,
        "run",
        path,
        "--policy",
        policy,
        "--authority",
        "tester",
        output="outer\n",
    )


def test_type_facts_do_not_cross_a_deferred_call_even_without_shadowing():
    errors = check(
        "drink box: Quenched[Int] = quenched(5)\n"
        "drink saved = condense box\n"
        "thirsty (saved != none) {\n"
        "    glass read() -> Int { return saved }\n"
        "    read()\n"
        "}\n"
    )
    assert [item.code for item in errors] == ["E023"], errors


def test_nested_callable_can_narrow_its_own_snapshot(tmp_path):
    source = write(
        tmp_path / "nested.thirsty",
        """glass score(box: Quenched[Int]) -> Int {
    glass read(value: Quenched[Int]) -> Int {
        drink saved = condense value
        thirsty (saved != none) { return saved }
        return 0
    }
    drink amount = condense box
    thirsty (amount != none) {
        glass use(snapshot: Int) -> Int { return snapshot + 1 }
        return use(amount) + read(box)
    }
    return read(box)
}
pour score(quenched(2))
pour score(quenched())
""",
    )
    policy = write(tmp_path / "policy.tarl", ALLOW)
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--authority",
        "tester",
        output="5\n0\n",
    )


def test_result_facts_do_not_narrow_mutable_variables_or_foreign_flags():
    errors = check(
        "drink mut result: Result[Int, String] = result ok(1)\n"
        "thirsty (result.is_ok) { drink value: Int = result.value }\n"
    )
    assert any(item.code == "E021" for item in errors)
    errors = check(
        'drink object: Dict[String, Bool] = {"is_ok": true, "value": false}\n'
        "thirsty (object.is_ok == true) { drink value: Bool = object.value }\n"
    )
    assert any(item.code == "E021" for item in errors)


def test_filtering_absence_preserves_distinct_writable_payload_types():
    errors = check(
        "glass accept(values: Reservoir[Int]) { return 0 }\n"
        "drink ints: Quenched[Reservoir[Int]] = quenched([1])\n"
        'drink texts: Quenched[Reservoir[String]] = quenched(["a"])\n'
        "drink selected = (condense ints) or (condense texts)\n"
        "thirsty (selected != none) { accept(selected) }\n"
    )
    assert any(item.code == "E021" for item in errors), errors


def test_branch_narrowing_cannot_authorize_stdout(tmp_path):
    run_both(
        tmp_path,
        "glass publish(value: Int) { pour value }\n"
        "drink box: Quenched[Int] = quenched(5)\n"
        "drink value = condense box\n"
        "thirsty (value != none) { publish(value) }\n",
        "",
        policy_text="when true => DENY\n",
        code=2,
        error="governance denied",
    )
