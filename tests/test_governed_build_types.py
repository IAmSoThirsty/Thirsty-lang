"""Check typed dependency closure at artifact build and verification."""

import pytest

from .test_js_source_modules import launch, write


@pytest.mark.parametrize(
    ("statement", "diagnostic"),
    [
        ('pour metrics.scale("wrong")', "E021"),
        ("pour metrics.scale(1, 2, 3)", "E030"),
        ("pour metrics.unknown(1)", "module export 'unknown'"),
    ],
)
def test_build_refuses_invalid_imported_calls_before_artifact_output(
    tmp_path, statement, diagnostic
):
    write(
        tmp_path / "metrics.thirsty",
        "glass scale(n: Int, factor: Int = 2) -> Int { return n * factor }\n"
        'pour "initializer"\n',
    )
    entry = write(
        tmp_path / "main.thirsty",
        'import "metrics.thirsty" as metrics\n' + statement + "\n",
    )
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    error = launch(
        tmp_path,
        "build",
        entry,
        "--policy",
        policy,
        code=1,
        output="",
        error=diagnostic,
    )
    assert "main.thirsty:2:" in error.stderr
    assert not entry.with_suffix(".js").exists()
    assert not entry.with_suffix(".manifest.json").exists()


def test_build_reports_transitive_dependency_error_at_its_call_site(tmp_path):
    write(tmp_path / "sub" / "math.thirsty", "glass constant() -> Int { return 2 }\n")
    write(
        tmp_path / "sub" / "bridge.thirsty",
        'import "math.thirsty" as numbers\n'
        "glass total() -> String { return numbers.constant() }\n",
    )
    entry = write(tmp_path / "main.thirsty", 'import "sub/bridge.thirsty" as bridge\n')
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    error = launch(
        tmp_path, "build", entry, "--policy", policy, code=1, output="", error="E023"
    )
    assert "sub/bridge.thirsty:2:" in error.stderr
    assert not entry.with_suffix(".manifest.json").exists()


def test_rebuild_and_launch_refuse_inconsistent_imports_and_keep_old_artifact(tmp_path):
    module = write(
        tmp_path / "math.thirsty", "glass scale(n: Int) -> Int { return 2 * n }\n"
    )
    entry = write(
        tmp_path / "main.thirsty",
        'import "math.thirsty" as maths\npour maths.scale(5)\n',
    )
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    artifact = entry.with_suffix(".js")
    manifest = entry.with_suffix(".manifest.json")
    launch(tmp_path, "build", entry, "--policy", policy)
    previous = (artifact.read_bytes(), manifest.read_bytes())

    module.write_text(
        'glass scale(n: String) -> String { return n }\npour "initializer"\n',
        encoding="utf-8",
    )
    launch(
        tmp_path, "build", entry, "--policy", policy, code=1, output="", error="E021"
    )
    launch(
        tmp_path,
        "run-js",
        artifact,
        "--policy",
        policy,
        "--authority",
        "reviewer",
        code=1,
        output="",
        error="E021",
    )
    assert (artifact.read_bytes(), manifest.read_bytes()) == previous


def test_node_binds_transitive_nominal_aliases_to_each_import_instance(tmp_path):
    write(
        tmp_path / "rows.thirsty",
        """struct Row { count: Int }
glass make(n: Int) -> Row { return new Row(n) }
""",
    )
    write(
        tmp_path / "facade.thirsty",
        """import "rows.thirsty" as rows
drink Item = rows.Row
glass make(n: Int) -> Item { return rows.make(n) }
glass read(row: Item) -> Int { return row.count }
""",
    )
    entry = write(
        tmp_path / "main.thirsty",
        """import "facade.thirsty" as left
import "facade.thirsty" as right
pour left.read(left.make(7))
pour right.read(right.make(11))
drink dynamic: Any = right.make(15)
spillage { pour left.read(dynamic) }
error { pour "nominal denied" }
""",
    )
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    launch(tmp_path, "build", entry, "--policy", policy)
    launch(
        tmp_path,
        "run-js",
        entry.with_suffix(".js"),
        "--policy",
        policy,
        "--authority",
        "reviewer",
        output="7\n11\nnominal denied\n",
    )
    with entry.open("a", encoding="utf-8") as output:
        output.write("pour left.read(right.make(15))\n")
    launch(
        tmp_path, "build", entry, "--policy", policy, code=1, output="", error="E021"
    )
