"""Source module exports stay read-only even through dynamic values."""

import json

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import write


def test_guest_source_namespace_is_read_only_but_exported_values_keep_identity(
    tmp_path,
):
    library = write(
        tmp_path / "counts.thirsty",
        """drink count = 7
drink data: Dict[String, Int] = {"count": 7}
glass double(n: Int) -> Int effects [] { return n * 2 }
""",
    )
    facade = write(tmp_path / "facade.thirsty", 'import "counts.thirsty" as values\n')
    imports = (
        "["
        + ", ".join(
            json.dumps(target) for target in (str(library), str(facade), "thirst::json")
        )
        + "]"
    )
    policy = (
        f'when action == "import" and target in {imports} => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n"
    )
    source = """import "facade.thirsty" as facade
import "thirst::json" as json

glass member(target: Any) { target.count = 99 }
glass indexed(target: Any) { target["added"] = 99 }
glass read(target: Any) { return target["count"] }
glass update(target: Any) { json.set(target, "double", none) }
glass only_data(value: Dict[String, Any]) { return value }
glass pass_to_dict(target: Any) { return only_data(target) }

spillage { member(facade.values); pour "member write succeeded" }
error { pour "member read-only" }
spillage { indexed(facade.values); pour "index write succeeded" }
error { pour "index read-only" }
spillage { update(facade.values); pour "dictionary write succeeded" }
error { pour "dictionary read-only" }
spillage { pass_to_dict(facade.values); pour "namespace became a dictionary" }
error { pour "not dictionary data" }
pour read(facade.values)
pour facade.values.double(7)
facade.values.data.count = 12
drink dict_alias = facade.values.data
member(dict_alias)
pour facade.values.data.count
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy),
        output=(
            "member read-only\nindex read-only\ndictionary read-only\n"
            "not dictionary data\n7\n14\n99\n"
        ),
    )


def test_module_identity_truth_and_display_match_on_both_hosts(tmp_path):
    module = write(tmp_path / "empty.thirsty", "// empty module\n")
    policy = (
        f'when action == "import" and target == {json.dumps(str(module))} => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n"
    )
    source = """import "empty.thirsty" as first
import "empty.thirsty" as second
glass equal(left: Any, right: Any) -> Bool { return left == right }
glass label(value: Any) -> String {
    thirsty (value) { return "truthy" }
    return "falsey"
}
pour equal(first, first)
pour equal(first, second)
pour equal([first], [second])
pour label(first)
pour first
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy),
        output="True\nFalse\nFalse\ntruthy\n<module>\n",
    )
