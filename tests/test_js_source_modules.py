"""Governed source closure parity and fail-closed loading tests."""

import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang import cli
from utf.thirsty_lang.js_modules import compile_source_closure


def write(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source.encode("utf-8"))
    return path


def source_graph(entry):
    program, errors, _ = cli._lex_parse_check(str(entry))
    assert not errors
    return compile_source_closure(entry, program, cli._check_source)


def policy_file(project, *permitted):
    targets = ", ".join(json.dumps(str(path.resolve())) for path in permitted)
    return write(
        project / "launch.tarl",
        f'when action == "import" and target in [{targets}] => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )


def launch(cwd, *args, code=0, output=None, error=None):
    command = tuple(map(str, args))
    traced = any(
        os.environ.get(key)
        for key in ("COVERAGE_PROCESS_CONFIG", "COVERAGE_PROCESS_START")
    )
    if (
        traced
        and command[:1] in (("run",), ("run-js",))
        and not any(arg.split("=", 1)[0] == "--timeout-seconds" for arg in command[1:])
    ):
        # Keep semantics fixtures bounded while Python broker launches are traced.
        command = (command[0], "--timeout-seconds", "120", *command[1:])
    launched = subprocess.run(
        [sys.executable, "-I", "-B", "-m", "utf.thirsty_lang.cli", *command],
        cwd=cwd,
        env={**os.environ, "PYTHONUTF8": "1"},
        capture_output=True,
        encoding="utf-8",
        timeout=150 if traced else 60,
    )
    assert launched.returncode == code, (launched.stdout, launched.stderr)
    if output is not None:
        assert launched.stdout == output, (launched.stdout, launched.stderr)
    if error is not None:
        assert error.lower() in launched.stderr.lower(), launched.stderr
    return launched


@pytest.fixture
def project(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for source-module parity")
    root = tmp_path / "application"
    root.mkdir()
    return root


def build(project, source, policy):
    launch(project.parent, "build", source, "--target", "js", "--policy", policy)
    return source.with_suffix(".js")


def run(project, program, policy, **expected):
    host = "run-js" if program.suffix == ".js" else "run"
    return launch(
        project.parent,
        host,
        program,
        "--policy",
        policy,
        "--authority",
        "module-runner",
        **expected,
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_batch_output_requires_an_explicit_governed_write(project, host):
    workspace = project.parent
    fixture = write(workspace / "fixture.txt", "synthetic fixture record")
    read_targets = json.dumps(
        [canonical_path(str(fixture)), "thirst::fs.read_file:fixture.txt"]
    )
    import_allow = 'when action == "import" and target == "thirst::fs" => ALLOW\n'
    read_allow = f'when action == "read" and target in {read_targets} => ALLOW\n'
    stdout_allow = 'when action == "write" and target == "stdout" => ALLOW\n'
    source = 'module report: governed\nimport "thirst::fs" as fs\n'
    read = 'fs.read_file("fixture.txt", 1024)\n'

    def invoke(name, expression, write_rule="", *, allow_read=True, **expected):
        program = write(project / f"{name}.thirsty", source + expression)
        input_rules = import_allow + (read_allow if allow_read else "")
        policy = write(
            project / f"{name}.tarl", input_rules + write_rule + "when true => DENY\n"
        )
        args = ["--policy", policy, "--authority", "fixture-reader"]
        if host == "run-js":
            program = build(project, program, policy)
            manifest = json.loads(
                program.with_suffix(".manifest.json").read_text(encoding="utf-8")
            )
            assert manifest["build"]["implicit_main_output"] is False
        else:
            args.extend(["--path-guard-root", workspace])
        return launch(workspace, host, program, *args, **expected)

    invoke("implicit", read, output="")
    invoke("implicit_with_permission", read, stdout_allow, output="")
    invoke("main_binding", "drink main = " + read, output="")
    invoke(
        "main_binding_with_permission", "drink main = " + read, stdout_allow, output=""
    )
    invoke("implicit_read_denied", read, allow_read=False, code=2, output="")
    denied = invoke("explicit_denied", "pour " + read, code=2, output="")
    assert fixture.read_text(encoding="utf-8") not in denied.stderr
    invoke(
        "explicit_allowed",
        "pour " + read,
        stdout_allow,
        output="synthetic fixture record\n",
    )


def test_nested_relative_imports_fresh_state_and_dependency_drift(project):
    math = write(
        project / "math.thirsty",
        "module math: pure\n"
        'import "thirst::collections" as c\n'
        "glass twice(n: Int) -> Int { return n * 2 }\n",
    )
    counter = write(
        project / "workers" / "counter.thirsty",
        'import "../math.thirsty" as math\n'
        "drink values = [0]\n"
        "glass next_value(n: Int) { values[0] = values[0] + math.twice(n); return values[0] }\n",
    )
    entry = write(
        project / "application.thirsty",
        'import "./workers/counter.thirsty" as first\n'
        'import "workers/counter.thirsty" as second\n'
        "pour first.next_value(3)\n"
        "pour second.next_value(2)\n"
        "pour first.next_value(1)\n",
    )
    policy = policy_file(project, math, counter)
    policy.write_text(
        'when action == "import" and target == "thirst::collections" => ALLOW\n'
        + policy.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    artifact = build(project, entry, policy)
    run(project, entry, policy, output="6\n4\n8\n")
    run(project, artifact, policy, output="6\n4\n8\n")
    manifest = json.loads(
        entry.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["build"]["source_dependencies"] == [
        {
            "path": "math.thirsty",
            "sha256": hashlib.sha256(math.read_bytes()).hexdigest(),
        },
        {
            "path": "workers/counter.thirsty",
            "sha256": hashlib.sha256(counter.read_bytes()).hexdigest(),
        },
    ]
    targets = {
        (effect["action"], effect["target"])
        for effect in manifest["build"]["supported_effects"]
    }
    assert {
        ("import", str(math.resolve())),
        ("import", str(counter.resolve())),
        ("import", "thirst::collections"),
    } <= targets
    with math.open("ab") as source:
        source.write(b"\n// New comment, identical executable statements.\n")
    run(project, artifact, policy, code=1, output="", error="does not match")
    assert build(project, entry, policy) == artifact
    run(project, artifact, policy, output="6\n4\n8\n")


def test_transitive_import_denial_precedes_initializer(project):
    denied = write(project / "denied.thirsty", 'pour "should never run"\n')
    parent = write(project / "parent.thirsty", 'import "denied.thirsty" as denied\n')
    entry = write(
        project / "application.thirsty",
        'import "parent.thirsty" as parent\npour "unreachable"\n',
    )
    policy = policy_file(project, parent)
    artifact = build(project, entry, policy)
    for target in (entry, artifact):
        run(project, target, policy, code=2, output="", error=str(denied.resolve()))


def test_definer_purity_follows_reexported_callback_and_restores_caller(project):
    callback = write(
        project / "callback.thirsty",
        'module callback: core\nglass say() { pour "effect" }\n',
    )
    pure = write(
        project / "wrap.thirsty",
        "module wrap: pure\n"
        'import "callback.thirsty" as callback\n'
        "glass invoke(fn) { fn() }\n",
    )
    entry = write(
        project / "application.thirsty",
        'import "wrap.thirsty" as wrap\n'
        'import "callback.thirsty" as direct\n'
        'spillage { wrap.callback.say() } error { pour "pure re-export" }\n'
        'spillage { wrap.invoke(direct.say) } error { pour "pure callback" }\n'
        "direct.say()\n",
    )
    policy = policy_file(project, pure, callback)
    artifact = build(project, entry, policy)
    for target in (entry, artifact):
        run(project, target, policy, output="pure re-export\npure callback\neffect\n")


def test_nominals_are_distinct_for_separate_imports(project):
    decl = write(project / "enum.thirsty", "enum State { Ready }\n")
    entry = write(
        project / "application.thirsty",
        'import "enum.thirsty" as first\n'
        'import "enum.thirsty" as second\n'
        "pour first.State.Ready == first.State.Ready\n"
        "pour first.State.Ready == second.State.Ready\n",
    )
    policy = policy_file(project, decl)
    artifact = build(project, entry, policy)
    for target in (entry, artifact):
        run(project, target, policy, output="True\nFalse\n")


@pytest.mark.parametrize(
    ("dependency", "source", "error"),
    [
        ("../outside.thirsty", "", "escapes the entry directory"),
        ("sub/../outside.thirsty", "", "portable relative file path"),
        ("entry.thirsty", "", "Cyclic local source import"),
        (
            "other.thirsty",
            'import "entry.thirsty" as cycle\n',
            "Cyclic local source import",
        ),
        ("other.thirsty", 'pour "unclosed\n', "Invalid local source import"),
        (
            "other.thirsty",
            'drink value: Int = "wrong"\n',
            "Invalid local source import",
        ),
        pytest.param(
            "other.thirsty", "#" * 270_000, "exceeds max_bytes", id="byte-limit"
        ),
    ],
)
def test_source_closure_refuses_out_of_scope_invalid_or_oversized_input(
    tmp_path, dependency, source, error
):
    project = tmp_path / "application"
    entry = write(project / "entry.thirsty", f'import "{dependency}" as imported\n')
    if dependency == "other.thirsty":
        write(project / dependency, source)
    with pytest.raises(ValueError, match=error):
        source_graph(entry)


def test_source_closure_never_follows_import_symlink(tmp_path):
    outside = write(tmp_path / "outside.thirsty", 'pour "outside"\n')
    project = tmp_path / "application"
    entry = write(project / "entry.thirsty", 'import "other.thirsty" as imported\n')
    try:
        (project / "other.thirsty").symlink_to(outside)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Host did not permit the symlink fixture: {exc}")
    with pytest.raises(ValueError, match="Cannot read local source import"):
        source_graph(entry)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows may alias filename case")
def test_source_closure_does_not_alias_policy_path_case(tmp_path):
    project = tmp_path / "application"
    entry = write(project / "entry.thirsty", 'import "Other.thirsty" as imported\n')
    write(project / "other.thirsty", "drink value = 1\n")
    with pytest.raises(ValueError, match="Cannot read local source import"):
        source_graph(entry)


def test_strict_caller_restricts_imported_core_callback(project):
    worker = write(
        project / "worker.thirsty",
        "module worker: core\n"
        'glass uninitialized() { drink missing; pour "unexpected" }\n',
    )
    entry = write(
        project / "application.thirsty",
        "module app: strict\n"
        'import "worker.thirsty" as worker\n'
        'spillage { worker.uninitialized() } error { pour "strict restriction preserved" }\n',
    )
    policy = policy_file(project, worker)
    artifact = build(project, entry, policy)
    for target in (entry, artifact):
        run(project, target, policy, output="strict restriction preserved\n")


def test_locked_node_binds_v2_project_and_checks_import_authority(project):
    leaf = write(
        project / "src" / "value.thirsty",
        "// Legacy line endings retain their meaning.\rdrink number = 7\r",
    )
    bridge = write(
        project / "src" / "workers" / "bridge.thirsty",
        'import "../value.thirsty" as value\n'
        "glass number() { return value.number }\n",
    )
    main = write(
        project / "src" / "main.thirsty",
        '// Entry uses CR-only lines.\rimport "workers/bridge.thirsty" as bridge\r'
        "pour bridge.number()\r",
    )
    other = write(project / "other.thirsty", "drink unused = 1\n")
    policy = policy_file(project, leaf, bridge)
    artifact = main.with_suffix(".js")
    options = ("--policy", policy)
    launch(project, "lock")
    lockfile = project / "thirsty.lock"
    original = json.loads(lockfile.read_text(encoding="utf-8"))
    launch(project, "build", main, "--locked", *options)
    manifest = json.loads(
        main.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    fingerprint = manifest["build"]["project_lock"]["integrity"]
    assert {
        "path": "value.thirsty",
        "sha256": hashlib.sha256(leaf.read_bytes()).hexdigest(),
    } in manifest["build"]["source_dependencies"]
    assert (
        f"// Thirsty-Lang project lock: {fingerprint}\n"
        in artifact.read_bytes().decode()
    )
    run_options = (*options, "--authority", "locked-reader")
    locked = ("--locked", *run_options)

    launch(
        project,
        "run-js",
        artifact,
        *run_options,
        code=1,
        output="",
        error="lock selection",
    )
    launch(project, "run-js", artifact, *locked, output="7\n")
    launch(
        project,
        "run",
        main,
        *locked,
        output="Lockfile verified. Content integrity checks enabled.\n7\n",
    )
    lockfile.write_text(json.dumps(original, sort_keys=True), encoding="utf-8")
    launch(project, "run-js", artifact, *locked, output="7\n")

    # Unexecuted but inventoried content remains bound to the build.
    other.write_bytes(b"drink unused = 2\n")
    launch(
        project,
        "run-js",
        artifact,
        *locked,
        code=1,
        output="",
        error="integrity check failed",
    )
    launch(project, "lock")
    launch(
        project, "run-js", artifact, *locked, code=1, output="", error="lock selection"
    )
    launch(project, "build", main, "--locked", *options)
    launch(project, "run-js", artifact, *locked, output="7\n")

    leaf.write_bytes(leaf.read_bytes().replace(b"\r", b"\n"))
    launch(
        project, "run-js", artifact, *locked, code=1, output="", error="value.thirsty"
    )
    launch(project, "lock")
    policy_file(project, bridge)
    launch(project, "build", main, "--locked", *options)
    launch(
        project, "run-js", artifact, *locked, code=2, output="", error="value.thirsty"
    )
    launch(project, "run", main, *locked, code=2, error="value.thirsty")


def test_locked_build_requires_complete_inventory_and_policy_bound_target(project):
    main = write(project / "main.thirsty", 'import "child.thirsty" as child\n')
    child = write(project / "child.thirsty", 'import "thirst::collections" as c\n')
    policy = policy_file(project, child)
    options = ("--locked", "--policy", policy)
    launch(project, "build", main, *options, code=1, output="", error="thirsty.lock")
    launch(project, "lock")
    artifact = main.with_suffix(".js")
    launch(
        project,
        "build",
        main,
        *options,
        "--target",
        "llvm-ir",
        "--allow-governance-loss",
        code=1,
        output="",
        error="requires the policy-bound Node target",
    )
    assert not artifact.exists()
    assert not main.with_suffix(".ll").exists()
    launch(project, "build", main, "--policy", policy)
    launch(
        project,
        "run-js",
        artifact,
        *options,
        "--authority",
        "locked-reader",
        code=1,
        output="",
        error="lock selection",
    )

    lockfile = project / "thirsty.lock"
    lock = json.loads(lockfile.read_text(encoding="utf-8"))
    lock["sources"].pop(child.name)
    lockfile.write_text(json.dumps(lock), encoding="utf-8")
    before = artifact.read_bytes()
    launch(
        project, "build", main, *options, code=1, output="", error="not in thirsty.lock"
    )
    assert artifact.read_bytes() == before


def test_node_rechecks_consumed_bytes_after_project_verification(tmp_path):
    from utf.thirsty_lang.module_system import LockedImports
    from utf.thirsty_lang.package_manager import create_thirsty_lock

    main = write(tmp_path / "main.thirsty", 'import "child.thirsty" as child\n')
    child = write(tmp_path / "child.thirsty", "drink number = 7\n")
    create_thirsty_lock(str(tmp_path))
    lock = LockedImports(str(tmp_path))
    program, _ = cli._checked_build_source(main, lock=lock)
    child.write_bytes(b"drink number = 8\n")
    with pytest.raises(ImportError, match="child.thirsty.*changed"):
        compile_source_closure(main.resolve(), program, cli._check_source, lock=lock)

    main.write_bytes(b"pour 99\n")
    with pytest.raises(ImportError, match="main.thirsty.*changed"):
        cli._checked_build_source(main, lock=lock)
