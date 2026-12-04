"""Exercise the policy-bound Node host through the console launcher of an installed wheel."""

import argparse
import json
import os
import shutil
import subprocess
import sysconfig
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

CHECKOUT = Path(__file__).resolve().parents[1]
FIXTURES = CHECKOUT / "docs/operations/fixtures/portable-collections"
FLOW_FIXTURES = FIXTURES.with_name("portable-control-flow")
REPORT = CHECKOUT / "src/utf/examples/data_report"
READER_POLICY = (
    'when action == "write" and target == "stdout" and authority == "reader" => ALLOW\n'
    "when true => DENY\n"
)
IMPORT_POLICY = (
    'when authority == "reader" and action == "import" and target in '
    '["thirst::json", "thirst::collections"] => ALLOW\n'
)


def installed_launcher() -> Path:
    package = Path(str(files("utf"))).resolve()
    libraries = [
        Path(sysconfig.get_path(key)).resolve() for key in ("purelib", "platlib")
    ]
    if not any(package.is_relative_to(library) for library in libraries):
        raise RuntimeError(f"Expected an installed utf package, found {package}")
    name = "thirsty.exe" if os.name == "nt" else "thirsty"
    cli = Path(sysconfig.get_path("scripts")) / name
    if not cli.is_file():
        raise FileNotFoundError(f"Installed console launcher is missing: {cli}")
    return cli


def verify(work: Path) -> None:
    cli = installed_launcher()
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    environment.pop("THIRSTY_REPORT_INPUT", None)
    environment.pop("THIRSTY_SLICE_BOUND", None)
    environment.pop("THIRSTY_RECOVERY_FIXTURE", None)
    policy = work / "reader.tarl"
    policy.write_text(READER_POLICY, encoding="utf-8")

    def check(
        *args: str,
        code: int = 0,
        stdout: str | None = None,
        errors: tuple[str, ...] = (),
        stderr_absent: tuple[str, ...] = (),
    ) -> None:
        result = subprocess.run(
            [cli, *args],
            cwd=work,
            env=environment,
            text=True,
            capture_output=True,
            encoding="utf-8",
            timeout=90,
        )
        expected_stdout = "" if code else stdout
        if (
            result.returncode != code
            or (expected_stdout is not None and result.stdout != expected_stdout)
            or any(error.lower() not in result.stderr.lower() for error in errors)
            or any(text in result.stderr for text in stderr_absent)
        ):
            raise AssertionError(
                f"{cli.name} {' '.join(args)}\n"
                f"Expected exit {code}, stdout {expected_stdout!r}, stderr containing {errors!r}.\n"
                f"Got exit {result.returncode}, stdout {result.stdout!r}, stderr {result.stderr!r}."
            )

    def build(source: Path, bound_policy: Path = policy) -> Path:
        check("build", source.name, "--target", "js", "--policy", bound_policy.name)
        artifact = source.with_suffix(".js")
        manifest = json.loads(
            source.with_suffix(".manifest.json").read_text(encoding="utf-8")
        )
        if not artifact.is_file() or manifest["build"]["governance_loss"] is not False:
            raise AssertionError(
                f"Missing governed JavaScript artifact for {source.name}"
            )
        return artifact

    def launch(
        artifact: Path,
        authority: str = "reader",
        selected: Path = policy,
        *,
        limits: tuple[str, ...] = (),
        code: int = 0,
        stdout: str | None = None,
        errors: tuple[str, ...] = (),
    ) -> None:
        check(
            "run-js",
            artifact.name,
            "--policy",
            selected.name,
            "--authority",
            authority,
            *limits,
            code=code,
            stdout=stdout,
            errors=errors,
        )

    for collection in ("list", "dict"):
        for kind in ("valid", "invalid", "dynamic"):
            fixture = FIXTURES / f"{collection}-alias-{kind}.thirsty"
            shutil.copyfile(fixture, work / fixture.name)

        valid_source = work / f"{collection}-alias-valid.thirsty"
        with valid_source.open("a", encoding="utf-8") as stream:
            stream.write(
                '\nthirsty (main != 2) { throw "collection alias result changed" }\n'
            )
        valid = build(valid_source)
        launch(valid, stdout="")
        launch(valid, "visitor", stdout="")
        invalid = work / f"{collection}-alias-invalid.thirsty"
        check(
            "build",
            invalid.name,
            "--target",
            "js",
            "--policy",
            policy.name,
            code=1,
            errors=("E021", "4:1"),
        )
        if any(
            invalid.with_suffix(suffix).exists() for suffix in (".js", ".manifest.json")
        ):
            raise AssertionError(
                f"The statically invalid {collection} emitted a build artifact"
            )
        dynamic = build(work / f"{collection}-alias-dynamic.thirsty")
        launch(dynamic, code=1, errors=("4:1", "requires Int"))

    def reference_run(
        source, authority="reader", selected=policy, *, limits=(), **expectation
    ):
        check(
            "run",
            source.name,
            "--policy",
            selected.name,
            "--authority",
            authority,
            *limits,
            **expectation,
        )

    flow_cases = (
        ("report-flow", 0, "19\n", ()),
        ("implicit-control-result", 0, "17\n", ()),
        ("report-throw", 1, "", ("negative quantity",)),
        ("iteration-mutation", 1, "", ("dictionary changed size during iteration",)),
        ("iteration-invalid", 1, "", ("not iterable",)),
        ("untaken-output", 0, "", ()),
    )
    for name, code, stdout, errors in flow_cases:
        fixture = FLOW_FIXTURES / f"{name}.thirsty"
        source = work / fixture.name
        shutil.copyfile(fixture, source)
        artifact = build(source)
        expectation = {"code": code, "stdout": stdout, "errors": errors}
        authority = "visitor" if name == "untaken-output" else "reader"
        reference_run(source, authority, **expectation)
        launch(artifact, authority, **expectation)
        if name in ("report-flow", "report-throw"):
            reference_run(source, "visitor", code=2, errors=("denied",))
            launch(artifact, "visitor", code=2, errors=("denied",))

    slices = work / "sequence-window.thirsty"
    slices.write_text(
        "module sequence_window: governed\n"
        "glass receiver(rows: Any) {\n"
        '    pour "receiver"\n'
        "    return rows\n"
        "}\n"
        "glass bound(label: String, value: Int) -> Int {\n"
        "    pour label\n"
        "    return value\n"
        "}\n"
        "drink rows: Reservoir[Reservoir[Int]] = [[10], [20], [30]]\n"
        "drink window: Reservoir[Reservoir[Int]] = "
        'receiver(rows)[bound("start", -1):bound("stop", -4):bound("step", -2)]\n'
        "window[0][0] = 7\n"
        "window[0] = [8]\n"
        "pour rows\n"
        "pour window\n"
        'drink label = "id\U0001f30ae\u0301Z"\n'
        "pour label[2:-1]\n"
        "pour label[::-2]\n"
        "pour window[none:none:999999999999999999999999]\n",
        encoding="utf-8",
    )
    slice_output = (
        "receiver\nstart\nstop\nstep\n[[10], [20], [7]]\n[[8], [10]]\n"
        "\U0001f30ae\u0301\nZed\n[[8]]\n"
    )
    reference_run(slices, stdout=slice_output)
    launch(build(slices), stdout=slice_output)

    guarded_bound = work / "guarded-slice-bound.thirsty"
    guarded_bound.write_text(
        "module guarded_slice_bound: governed\n"
        'import "thirst::env" as env\n'
        "glass before() -> Int {\n"
        '    env.get("THIRSTY_SLICE_BOUND")\n'
        "    return 0\n"
        "}\n"
        "glass after() -> Int {\n"
        '    pour "later bound"\n'
        "    return 2\n"
        "}\n"
        "pour [1, 2, 3][before():after()]\n",
        encoding="utf-8",
    )
    import_env = 'when action == "import" and target == "thirst::env" => ALLOW\n'
    read_env = (
        'when action == "read" and target == "thirst::env.get:THIRSTY_SLICE_BOUND" '
        'and authority == "reader" => ALLOW\n'
    )
    bound_denied = work / "bound-denied.tarl"
    bound_denied.write_text(import_env + READER_POLICY, encoding="utf-8")
    bound_allowed = work / "bound-allowed.tarl"
    bound_allowed.write_text(import_env + read_env + READER_POLICY, encoding="utf-8")
    reference_run(
        guarded_bound, selected=bound_denied, code=2, errors=("THIRSTY_SLICE_BOUND",)
    )
    launch(
        build(guarded_bound, bound_denied),
        selected=bound_denied,
        code=2,
        errors=("Governance denied",),
    )
    reference_run(guarded_bound, selected=bound_allowed, stdout="later bound\n[1, 2]\n")
    launch(
        build(guarded_bound, bound_allowed),
        selected=bound_allowed,
        stdout="later bound\n[1, 2]\n",
    )

    invalid_slice = work / "invalid-slice.thirsty"
    invalid_slice.write_text(
        "module invalid_slice: governed\npour [1, 2][::0]\n", encoding="utf-8"
    )
    reference_run(invalid_slice, code=1, errors=("slice step cannot be zero",))
    launch(build(invalid_slice), code=1, errors=("slice step cannot be zero",))

    scan_budget = work / "slice-work.thirsty"
    scan_budget.write_text(
        'module slice_work: governed\npour "' + "x" * 128 + '"[0:0]\n',
        encoding="utf-8",
    )
    launch(
        build(scan_budget),
        limits=("--max-steps", "20"),
        code=1,
        errors=("step limit exceeded",),
    )

    binary_policy = work / "binary-records.tarl"
    binary_policy.write_text(IMPORT_POLICY + READER_POLICY, encoding="utf-8")
    binary = work / "binary-records.thirsty"
    binary.write_text(
        "module binary_records: governed\n"
        'import "thirst::collections" as c\n'
        'import "thirst::json" as json\n'
        "drink header = c.tuple([7, 8])\n"
        'drink packet = c.encode_utf8("A\u03a9\U0001f30a")\n'
        "drink raw = c.bytes([0, 255, 65])\n"
        "drink nested: Reservoir[Int] = [1, 2]\n"
        "drink record = c.tuple([nested])\n"
        "record[:][0][1] = 3\n"
        "pour nested\n"
        "pour c.kind(header[::-1])\n"
        "pour c.kind(raw[:0])\n"
        "pour c.decode_utf8(packet[1:3])\n"
        "pour c.decode_utf8(packet[3:])\n"
        "pour c.to_list(raw[::-1])\n"
        'pour c.tuple([header[:1], raw, "it\'s"])\n'
        "pour json.stringify(header)\n"
        "pour c.sum(packet[:1] + c.bytes([4]))\n"
        "pour 2 * header\n"
        "pour header < c.tuple([7, 9])\n"
        "for unit in raw[:2] { pour unit }\n",
        encoding="utf-8",
    )
    binary_output = (
        "[1, 3]\ntuple\nbytes\n\u03a9\n\U0001f30a\n[65, 255, 0]\n"
        "((7,), b'\\x00\\xffA', \"it's\")\n[7, 8]\n69\n(7, 8, 7, 8)\nTrue\n0\n255\n"
    )
    reference_run(binary, selected=binary_policy, stdout=binary_output)
    launch(build(binary, binary_policy), selected=binary_policy, stdout=binary_output)
    reference_run(binary, code=2, errors=("import thirst::collections",))
    launch(build(binary), code=2, errors=("import thirst::collections",))

    for name, tail, error in (
        ("bad-byte", "pour c.bytes([256])", "integers from 0 to 255"),
        ("bad-utf8", "pour c.decode_utf8([192, 128])", "utf-8"),
        (
            "immutable-write",
            'drink t = c.tuple([1])\nt[0] = 2\npour "unreachable"',
            "list",
        ),
        ("byte-json", "pour json.stringify(c.bytes([1]))", "JSON"),
        ("repeat-overflow", "pour c.bytes() * 999999999999999999999999", "index-sized"),
        (
            "negative-repeat-overflow",
            "pour -999999999999999999999999 * c.tuple([1])",
            "index-sized",
        ),
    ):
        sample = work / (name + ".thirsty")
        sample.write_text(
            "module invalid_record: governed\n"
            'import "thirst::collections" as c\n'
            'import "thirst::json" as json\n' + tail + "\n",
            encoding="utf-8",
        )
        reference_run(sample, selected=binary_policy, code=1, errors=(error,))
        launch(
            build(sample, binary_policy),
            selected=binary_policy,
            code=1,
            errors=(error,),
        )

    recovery_policy = work / "recovery.tarl"
    recovery_policy.write_text(
        IMPORT_POLICY
        + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
        + 'when action == "read" and target == "thirst::fs.read_file:absent-report.json" => ALLOW\n'
        + READER_POLICY,
        encoding="utf-8",
    )
    recovery = work / "recover-report.thirsty"
    recovery.write_text(
        "module recover_report: governed\n"
        'import "thirst::json" as json\n'
        'import "thirst::fs" as fs\n'
        "glass thrown_value() -> Int {\n"
        '    spillage { throw {"status": 2, "executionStop": true, "result": 4} }\n'
        "    error (failure) { return failure.result }\n"
        "    error { return 99 }\n"
        "}\n"
        "glass body_value() -> Int { cleanup { 7 } finally { 88 } }\n"
        'glass with_return() -> Int { cleanup { return 5 } finally { pour "return cleanup" } }\n'
        "glass settle_return() -> Reservoir[Int] {\n"
        "    drink raw: Any = [1]\n"
        "    cleanup { return raw } finally {\n"
        '        raw[0] = "temporary"\n'
        "        raw[0] = 2\n"
        "    }\n"
        "}\n"
        "drink events = []\n"
        "spillage {\n"
        '    cleanup { json.parse("{") } finally { push(events, "cleanup") }\n'
        '} error { push(events, "recovered JSON") }\n'
        'spillage { fs.read_file("absent-report.json") } error { push(events, "recovered file") }\n'
        "pour thrown_value()\n"
        "pour body_value()\n"
        "pour with_return()\n"
        "pour settle_return()[0]\n"
        "pour json.stringify(events)\n",
        encoding="utf-8",
    )
    recovery_output = (
        '4\n7\nreturn cleanup\n5\n2\n["cleanup", "recovered JSON", "recovered file"]\n'
    )
    reference_run(recovery, selected=recovery_policy, stdout=recovery_output)
    launch(
        build(recovery, recovery_policy),
        selected=recovery_policy,
        stdout=recovery_output,
    )

    bad_return = (
        "glass checked_return() -> Reservoir[Int] {\n"
        '    drink raw: Any = ["bad"]\n'
        "    spillage { return raw } error { return [99] }\n"
        "}\n"
    )
    for name, body, expectation in (
        (
            "invalid_return",
            "pour checked_return()[0]\n",
            {"code": 1, "errors": ("requires Int",)},
        ),
        (
            "return_recovery",
            'spillage { checked_return() } error { pour "caller handled" }\n',
            {"stdout": "caller handled\n"},
        ),
    ):
        source = work / (name + ".thirsty")
        source.write_text(
            f"module {name}: governed\n" + bad_return + body, encoding="utf-8"
        )
        reference_run(source, **expectation)
        launch(build(source), **expectation)

    denial_policy = work / "recovery-denied.tarl"
    denial_policy.write_text(
        'when action == "import" and target == "thirst::env" => ALLOW\n'
        + READER_POLICY,
        encoding="utf-8",
    )
    denied_recovery = work / "denied-recovery.thirsty"
    denied_recovery.write_text(
        "module denied_recovery: governed\n"
        'import "thirst::env" as env\n'
        "glass run() -> Int {\n"
        "    cleanup {\n"
        '        spillage { env.get("THIRSTY_RECOVERY_FIXTURE") }\n'
        '        error { pour "handler ran"\n'
        "            return 6\n"
        "        }\n"
        "    } finally {\n"
        '        pour "finalizer ran"\n'
        "        return 7\n"
        "    }\n"
        "}\n"
        "pour run()\n",
        encoding="utf-8",
    )
    reference_run(
        denied_recovery,
        selected=denial_policy,
        code=2,
        errors=("THIRSTY_RECOVERY_FIXTURE",),
    )
    launch(
        build(denied_recovery, denial_policy),
        selected=denial_policy,
        code=2,
        errors=("Governance denied",),
    )

    stopped_recovery = work / "stopped-recovery.thirsty"
    stopped_recovery.write_text(
        "module stopped_recovery: governed\n"
        "cleanup {\n"
        '    spillage { refill (true) {} } error { pour "handler ran" }\n'
        '} finally { pour "finalizer ran" }\n',
        encoding="utf-8",
    )
    limited = {
        "limits": ("--max-steps", "20"),
        "code": 1,
        "errors": ("step limit exceeded",),
    }
    reference_run(stopped_recovery, **limited)
    launch(build(stopped_recovery), **limited)

    record_work = work / "nominal-records.thirsty"
    record_work.write_text(
        "module nominal_records: governed\n"
        "enum State { Pending, Ready }\n"
        "enum OtherState { Pending, Ready }\n"
        "struct Row { value: Int; state: State }\n"
        "struct OtherRow { value: Int; state: State }\n"
        "drink Alias = Row\n"
        "drink Status = State\n"
        "struct Batch { rows: Reservoir[Alias]; phase: Status; note: Void }\n"
        "glass forward(input: Reservoir[Alias]) -> Reservoir[Row] { return input }\n"
        'drink row = new Alias(2, Status("Ready"))\n'
        "drink batch = Batch(forward([row]), Status.Ready, none)\n"
        'drink projects: Dict[String, Row] = {"primary": row}\n'
        'projects["primary"].value = 7\n'
        "drink foreign: Any = OtherRow(7, State.Ready)\n"
        "drink foreign_state: Any = OtherState.Ready\n"
        'spillage { batch.rows[0] = foreign } error { pour "different record rejected" }\n'
        'spillage { batch.phase = foreign_state } error { pour "different state rejected" }\n'
        "pour row.state\n"
        "pour batch.rows[0].value\n"
        "pour row == Alias(7, State.Ready)\n"
        "pour batch.note\n",
        encoding="utf-8",
    )
    nominal_output = "different record rejected\ndifferent state rejected\nState.Ready\n7\nTrue\nNone\n"
    reference_run(record_work, stdout=nominal_output)
    artifact = build(record_work)
    launch(artifact, stdout=nominal_output)
    reference_run(record_work, "visitor", code=2, errors=("denied",))
    launch(artifact, "visitor", code=2, errors=("denied",))

    for name, body, error in (
        (
            "bad_field",
            'drink wrong: Any = "bad"\npour Row(wrong).value\n',
            "requires Int",
        ),
        (
            "unknown_field",
            "drink row: Any = Row(1)\nrow.missing = 2\n",
            "no field",
        ),
        (
            "bad_variant",
            'enum State { Ready }\ndrink wrong: Any = "Unknown"\npour State(wrong)\n',
            "valid State",
        ),
    ):
        sample = work / (name + ".thirsty")
        sample.write_text(
            f"module {name}: governed\nstruct Row {{ value: Int }}\n" + body,
            encoding="utf-8",
        )
        reference_run(sample, code=1, errors=(error,))
        launch(build(sample), code=1, errors=(error,))

    unstable = work / "unstable-nominal-alias.thirsty"
    unstable.write_text(
        "module unstable_nominal_alias: governed\n"
        "struct Row { value: Int }\n"
        "struct Other { value: Int }\n"
        "drink mut Alias = Row\n"
        "drink replacement: Any = Other\n"
        "Alias = replacement\n"
        "struct Batch { item: Alias }\n"
        "drink item: Any = Other(1)\n"
        "pour Batch(item).item.value\n",
        encoding="utf-8",
    )
    reference_run(unstable, code=1, errors=("immutable constructor alias",))
    check(
        "build",
        unstable.name,
        "--target",
        "js",
        "--policy",
        policy.name,
        code=1,
        errors=("immutable constructor alias",),
    )
    if unstable.with_suffix(".js").exists():
        raise AssertionError(
            "An unstable constructor alias produced a runnable artifact"
        )

    infinite = work / "iteration-limit.thirsty"
    infinite.write_text(
        'module iteration_limit: governed\nrefill (true) {}\npour "unreachable"\n',
        encoding="utf-8",
    )
    loop = build(infinite)
    launch(loop, limits=("--max-steps", "25"), code=1, errors=("step limit exceeded",))
    launch(
        loop,
        limits=("--max-steps", "1000000000000", "--timeout-seconds", "0.5"),
        code=1,
        errors=("Node deadline exceeded",),
    )

    recursive = work / "call-depth.thirsty"
    recursive.write_text(
        "module call_depth: governed\n"
        "glass count(n: Int) -> Int {\n"
        "    thirsty (n == 0) { return 0 }\n"
        "    return 1 + count(n - 1)\n"
        "}\n"
        "pour count(5)\n",
        encoding="utf-8",
    )
    artifact = build(recursive)
    launch(artifact, limits=("--max-call-depth", "6"), stdout="5\n")
    launch(
        artifact,
        limits=("--max-call-depth", "5"),
        code=1,
        errors=("call depth limit exceeded",),
    )

    report_path = "src/utf/examples/data_report/orders.json"
    report_imports = IMPORT_POLICY + (
        'when authority == "reader" and action == "import" and target in '
        '["thirst::fs", "thirst::env"] => ALLOW\n'
    )
    env_read = (
        'when authority == "reader" and action == "read" and target == '
        '"thirst::env.get:THIRSTY_REPORT_INPUT" => ALLOW\n'
    )
    file_read = (
        'when authority == "reader" and action == "read" and target == '
        f'"thirst::fs.read_file:{report_path}" => ALLOW\n'
    )
    report_policy = work / "report.tarl"
    report_policy.write_text(
        report_imports + env_read + file_read + READER_POLICY, encoding="utf-8"
    )
    no_file = work / "report-no-file.tarl"
    no_file.write_text(report_imports + env_read + READER_POLICY, encoding="utf-8")
    no_output = work / "report-no-output.tarl"
    no_output.write_text(
        report_imports + env_read + file_read + "when true => DENY\n", encoding="utf-8"
    )
    private_policy = work / "private.tarl"
    private_policy.write_text(IMPORT_POLICY + "when true => DENY\n", encoding="utf-8")

    report = work / "data_report.thirsty"
    orders_file = work / report_path
    orders_file.parent.mkdir(parents=True)
    shutil.copyfile(REPORT / "main.thirsty", report)
    shutil.copyfile(REPORT / "orders.json", orders_file)
    expected_report = (
        json.dumps(
            {
                "orders": 4,
                "units": 8,
                "revenue_cents": 8900,
                "categories": [
                    {
                        "category": "books",
                        "orders": 2,
                        "units": 3,
                        "revenue_cents": 4400,
                    },
                    {
                        "category": "hardware",
                        "orders": 2,
                        "units": 5,
                        "revenue_cents": 4500,
                    },
                ],
            }
        )
        + "\n"
    )
    reference_run(report, selected=report_policy, stdout=expected_report)
    report_artifact = build(report, report_policy)
    report_manifest = json.loads(
        report.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    if report_manifest["build"]["supported_effects"] != [
        {"action": "import", "target": "thirst::collections"},
        {"action": "import", "target": "thirst::env"},
        {"action": "import", "target": "thirst::fs"},
        {"action": "import", "target": "thirst::json"},
        {"action": "read", "target_prefix": "thirst::fs.read_file:"},
        {"action": "read", "target_prefix": "thirst::fs.exists:"},
        {"action": "read", "target_prefix": "thirst::fs.list_dir:"},
        {"action": "read", "target_prefix": "thirst::env.get:"},
        {"action": "write", "target_prefix": "thirst::fs.write_file_atomic:"},
        {"action": "write", "target_prefix": "thirst::fs.mkdir:"},
        {"action": "write", "target": "stdout"},
    ]:
        raise AssertionError("Unexpected report effect manifest")
    launch(report_artifact, selected=report_policy, stdout=expected_report)
    reference_run(
        report, selected=policy, code=2, errors=("import thirst::collections",)
    )
    launch(
        build(report, policy),
        selected=policy,
        code=2,
        errors=("Governance denied",),
    )
    for restricted, target in (
        (no_file, "thirst::fs.read_file"),
        (no_output, "write stdout"),
    ):
        reference_run(report, selected=restricted, code=2, errors=(target,))
        launch(
            build(report, restricted),
            selected=restricted,
            code=2,
            errors=("Governance denied",),
        )

    (work / "other-orders.json").write_text("[]", encoding="utf-8")
    environment["THIRSTY_REPORT_INPUT"] = "other-orders.json"
    try:
        reference_run(
            report, selected=report_policy, code=2, errors=("other-orders.json",)
        )
        launch(
            build(report, report_policy),
            selected=report_policy,
            code=2,
            errors=("Governance denied",),
        )
        alternate = work / "report-alternate.tarl"
        alternate.write_text(
            report_imports
            + env_read
            + file_read.replace(report_path, "other-orders.json")
            + READER_POLICY,
            encoding="utf-8",
        )
        empty = '{"orders": 0, "units": 0, "revenue_cents": 0, "categories": []}\n'
        reference_run(report, selected=alternate, stdout=empty)
        launch(build(report, alternate), selected=alternate, stdout=empty)
        abort = work / "abort.thirsty"
        abort.write_text(
            'module abort: governed\nimport "thirst::env" as env\n'
            'throw env.get("THIRSTY_REPORT_INPUT")\n',
            encoding="utf-8",
        )
        check(
            "run-js",
            build(abort, no_output).name,
            "--policy",
            no_output.name,
            "--authority",
            "reader",
            code=1,
            errors=("execution failed",),
            stderr_absent=("other-orders.json",),
        )
    finally:
        environment.pop("THIRSTY_REPORT_INPUT")

    for label, payload, tail, selected, code, stdout, errors in (
        (
            "private_json",
            '{"9":9007199254740993,"1":-0.0}',
            "",
            private_policy,
            0,
            "",
            (),
        ),
        (
            "large_integer",
            '{"9":9007199254740993,"1":-0.0}',
            "pour result\n",
            report_policy,
            0,
            '{"9": 9007199254740993, "1": -0.0}\n',
            (),
        ),
        (
            "duplicate_json",
            '{"x":1,"x":2}',
            "",
            private_policy,
            1,
            "",
            ("duplicate key",),
        ),
    ):
        source = work / f"{label}.thirsty"
        source.write_text(
            f'module {label}: governed\nimport "thirst::json" as json\n'
            f"drink result = json.stringify(json.parse({json.dumps(payload)}))\n{tail}",
            encoding="utf-8",
        )
        expectation = {
            "selected": selected,
            "code": code,
            "stdout": stdout,
            "errors": errors,
        }
        reference_run(source, **expectation)
        launch(build(source, selected), **expectation)

    effect = work / "effect.thirsty"
    effect.write_text(
        'module effect: governed\npour "guest output"\n', encoding="utf-8"
    )
    check("build", effect.name, "--target", "js", code=1, errors=("--policy",))
    artifact = build(effect)
    launch(artifact, stdout="guest output\n")
    launch(artifact, "visitor", code=2, errors=("denied",))
    check(
        "run-js", artifact.name, "--authority", "reader", code=2, errors=("--policy",)
    )
    check(
        "run-js",
        artifact.name,
        "--policy",
        policy.name,
        code=2,
        errors=("--authority",),
    )

    other = work / "other.tarl"
    other.write_text("when true => ALLOW\n", encoding="utf-8")
    launch(artifact, selected=other, code=1, errors=("does not match",))
    with artifact.open("ab") as stream:
        stream.write(b"\n// changed after compilation\n")
    launch(artifact, code=1, errors=("does not match",))

    print(
        f"PASS {cli}: six collection fixtures, six dual-host control-flow fixtures, "
        "portable slices, immutable sequences, checked nominal records, structured recovery, bound policy, "
        "Node execution limits, report computation, "
        "private JSON, import and stdout policy, "
        "missing bindings, mismatched policy and changed artifact"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--work-dir", type=Path, help="Existing scratch directory outside the checkout"
    )
    args = parser.parse_args()
    with TemporaryDirectory(dir=args.work_dir) as directory:
        work = Path(directory).resolve()
        if work.is_relative_to(CHECKOUT):
            raise ValueError(f"Select a scratch directory outside {CHECKOUT}")
        verify(work)
