"""Count syntax consistently in staged JavaScript compiler validation."""

import pytest

from utf.thirsty_lang.source_limits import SourceLimitError, walk_ast

from .test_js_source_modules import build, launch, project, write  # noqa: F401


def declarations(count: int) -> str:
    return "".join(f"drink row{index} = {index}\n" for index in range(count))


@pytest.mark.parametrize(
    "header", ["", "module report: strict\n"], ids=["default-mode", "strict"]
)
def test_flat_report_builds_and_runs_on_both_hosts(project, header):  # noqa: F811
    source = write(
        project / "report.thirsty", header + declarations(2048) + "pour row2047\n"
    )
    policy = write(project / "allow.tarl", "when true => ALLOW\n")
    artifact = build(project, source, policy)

    for verb, program in (("run", source), ("run-js", artifact)):
        launch(
            project,
            verb,
            program,
            "--policy",
            policy,
            "--authority",
            "tester",
            output="2047\n",
        )


def test_node_rejects_a_module_over_its_syntax_node_limit(project):  # noqa: F811
    # The Program node and 2,500 initialized declarations total 5,001.
    source = write(project / "too_large.thirsty", declarations(2500))
    policy = write(project / "allow.tarl", "when true => ALLOW\n")
    launch(project, "check", source)
    launch(
        project,
        "build",
        source,
        "--policy",
        policy,
        code=1,
        error="JS AST analysis budget exceeded: AST exceeds 5000 nodes",
    )
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".manifest.json").exists()


def test_the_traversal_has_a_separate_field_visit_limit():
    assert list(walk_ast([0, 1, 2], max_nodes=1, max_items=4)) == []
    with pytest.raises(
        SourceLimitError, match="AST traversal exceeds 3 syntax and field visits"
    ):
        list(walk_ast([0, 1, 2], max_nodes=1, max_items=3))
