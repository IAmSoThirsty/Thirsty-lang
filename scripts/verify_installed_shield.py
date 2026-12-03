"""Verify one-use shield output and operator stop through both installed launchers."""

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sysconfig
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

from utf.tarl import keystore
from utf.tarl.authority import AuthorityIssuer

SITE = (2, 1)
POLICY = (
    'when authority_authenticated == true and action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)


def verify(work: Path) -> None:
    package = Path(str(files("utf"))).resolve()
    libraries = (Path(sysconfig.get_path(k)).resolve() for k in ("purelib", "platlib"))
    if not any(package.is_relative_to(p) for p in libraries):
        raise RuntimeError(f"Expected an installed utf package, got {package}")
    cli = Path(sysconfig.get_path("scripts")) / (
        "thirsty.exe" if os.name == "nt" else "thirsty"
    )
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    for result in verify_hosts(work, [str(cli)], env):
        print(result)


def verify_hosts(work: Path, command: list[str], env: dict[str, str]) -> list[str]:
    """Exercise independent CLI processes using the same private spend store."""
    work = work.resolve()
    state_dir = work / "shield-state"
    env = {**env, "THIRSTY_SHIELD_STATE_DIR": str(state_dir)}
    other_cwd = work / "second-launch"
    other_cwd.mkdir()
    policy = work / "stdout.tarl"
    policy.write_text(POLICY, encoding="utf-8")

    issuer_key = keystore.generate("shield-test-issuer", keystore.ROLE_AUTHORITY_ISSUER)
    key_file = work / "issuer.pub.json"
    issuer_key.public_only().write(str(key_file))
    issuer = AuthorityIssuer(issuer_key.key_id, issuer_key.private_bytes())

    def launch(args, cwd=work):
        return subprocess.run(
            [*command, *args], cwd=cwd, env=env, capture_output=True, timeout=90
        )

    def check(args, code, stdout=None, cwd=work):
        proc = launch(args, cwd)
        if proc.returncode != code or (stdout is not None and proc.stdout != stdout):
            raise AssertionError(
                f"{args!r} expected exit {code}, stdout {stdout!r}; "
                f"got exit {proc.returncode}, stdout {proc.stdout!r}, stderr {proc.stderr!r}"
            )
        return proc

    def issue(subject, grants):
        token_file = work / f"{subject}.claim.json"
        token = issuer.issue(subject, grants, ttl_seconds=1800)
        token_file.write_text(token.to_json(), encoding="utf-8")
        return token_file

    def arguments(host, source, token):
        args = [
            host,
            str(source if host == "run" else source.with_suffix(".js")),
            "--policy",
            str(policy),
        ]
        if token is None:
            return [*args, "--authority", "status-worker"]
        return [
            *args,
            "--authority-token",
            str(token),
            "--authority-key-file",
            str(key_file),
        ]

    def check_simultaneous(source, token):
        start = Barrier(2)

        def race(host, cwd):
            start.wait(timeout=15)
            return launch(arguments(host, source, token), cwd)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(race, "run", work)
            second = pool.submit(race, "run-js", other_cwd)
            results = sorted(
                (first.result(), second.result()), key=lambda p: p.returncode
            )
        winner, denied = results
        if (
            (winner.returncode, winner.stdout) != (0, b"ready\n")
            or (denied.returncode, denied.stdout) != (2, b"")
            or b"already spent" not in denied.stderr
        ):
            raise AssertionError(f"Both hosts raced one credential: {results!r}")

    results = []
    cases = (
        ("once", ['pour "ready"'], "matching", 0, b"ready\n"),
        (
            "local",
            ["drink count: Int = 3", "drink doubled = count + count", 'pour "ready"'],
            "matching",
            0,
            b"ready\n",
        ),
        ("spent", ['pour "ready"', 'pour "ready"'], "matching", 2, b"ready\n"),
        ("surrender", ["surrender()", 'pour "ready"'], "matching", 2, b""),
        ("surrender-only", ["surrender()"], "matching", 0, b""),
        ("missing-grant", ['pour "ready"'], "empty", 2, b""),
        ("unsigned", ['pour "ready"'], "unsigned", 2, b""),
    )
    for name, body, credential, code, output in cases:
        path = work / f"{name}.thirsty"
        source = (
            "module status: governed\nshield {\n    " + "\n    ".join(body) + "\n}\n"
        )
        path.write_bytes(source.encode("utf-8"))
        # Construct the issuer's grant from the specified wire format, independently of the compiler.
        source_digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        record_digest = hashlib.sha256(b"ready\n").hexdigest()
        expected = (
            [
                f"shield:v1:write:stdout:{source_digest}:{SITE[0]}:{SITE[1]}:{record_digest}"
            ]
            if 'pour "ready"' in body
            else []
        )
        check(["build", path.name, "--target", "js", "--policy", str(policy)], 0)
        manifest = json.loads(
            path.with_suffix(".manifest.json").read_text(encoding="utf-8")
        )["build"]
        effects = [{"action": "write", "target": "stdout"}] if expected else []
        if (
            manifest["shield"]["grants"] != expected
            or manifest["shield"]["site"] != list(SITE)
            or manifest["shield"]["max_publications_per_run"] != 1
            or manifest["supported_effects"] != effects
        ):
            raise AssertionError(f"Wrong shield manifest for {name}: {manifest!r}")
        for host, other in (("run", "run-js"), ("run-js", "run")):
            token = None
            if credential != "unsigned":
                grants = [] if credential == "empty" else expected
                token = issue(f"{name}-{host}", grants)
            check(arguments(host, path, token), code, output)
            if name == "once":
                # The signed content is identical under a new pathname, field order and spacing.
                copied = other_cwd / token.name
                claim = json.loads(token.read_text(encoding="utf-8"))
                copied.write_text(json.dumps(claim, sort_keys=True), encoding="utf-8")
                replay = check(arguments(other, path, copied), 2, b"", cwd=other_cwd)
                if b"already spent" not in replay.stderr:
                    raise AssertionError(
                        f"{other} refused replay for another reason: {replay.stderr!r}"
                    )

        if name == "once":
            check_simultaneous(path, issue("simultaneous-hosts", expected))
            if not (state_dir / "stdout.sqlite3").is_file():
                raise AssertionError(f"Missing shield spend ledger in {state_dir}")
            results.append(
                "PASS cross-host replay in both directions and simultaneous launches"
            )
            stopped, independent = uuid4().hex, uuid4().hex
            token = issue("operator-stop", expected)
            check(["shield-stop", stopped], 0, b"", cwd=other_cwd)
            check(["shield-stop", stopped], 0, b"")
            invalid = check(["shield-stop", "not-a-run-id"], 2, b"")
            if b"32 lowercase hexadecimal digits" not in invalid.stderr:
                raise AssertionError(f"Unexpected invalid ID error: {invalid.stderr!r}")
            for host in ("run", "run-js", "run", "run-js"):
                args = [*arguments(host, path, token), "--shield-run-id", stopped]
                denied = check(args, 2, b"", cwd=other_cwd)
                if b"shield run stopped by operator" not in denied.stderr:
                    raise AssertionError(f"Unexpected stop denial: {denied.stderr!r}")
            check(
                [*arguments("run-js", path, token), "--shield-run-id", independent],
                0,
                b"ready\n",
            )
            results.append(
                "PASS independent operator stop on both hosts and restarts; "
                "another run with the unused grant still published"
            )
            run_id, first, second = (uuid4().hex for _ in range(3))
            legacy_prefix, record_digest = expected[0].rsplit(":", 1)
            prefix = legacy_prefix.replace("shield:v1:", "shield:v2:", 1)
            older = issue(
                "retired-generation", [f"{prefix}:{run_id}:{first}:{record_digest}"]
            )
            current = issue(
                "active-generation", [f"{prefix}:{run_id}:{second}:{record_digest}"]
            )
            check(["shield-renew", run_id, first], 0, b"")
            renewal = ["shield-renew", run_id, second, "--previous", first]
            check(renewal, 0, b"", cwd=other_cwd)
            check(renewal, 0, b"")
            unbound = issue("unbound-managed-run", expected)
            inactive_args = ["--shield-run-id", run_id, "--shield-generation", first]
            active_args = ["--shield-run-id", run_id, "--shield-generation", second]
            for host in ("run", "run-js"):
                denied = check([*arguments(host, path, older), *inactive_args], 2, b"")
                if b"generation is no longer active" not in denied.stderr:
                    raise AssertionError(f"Wrong retired-generation denial from {host}")
                wrong = check([*arguments(host, path, older), *active_args], 2, b"")
                if b"has no grant for this stdout record" not in wrong.stderr:
                    raise AssertionError(f"Wrong scope-mismatch denial from {host}")
                fallback = check(
                    [*arguments(host, path, unbound), "--shield-run-id", run_id],
                    2,
                    b"",
                )
                if b"generation is no longer active" not in fallback.stderr:
                    raise AssertionError(
                        f"Unbound grant was not rejected for the managed run by {host}"
                    )
            check([*arguments("run-js", path, current), *active_args], 0, b"ready\n")
            spent = check([*arguments("run", path, current), *active_args], 2, b"")
            if b"already spent" not in spent.stderr:
                raise AssertionError(
                    "Generation-bound grant did not share the spend ledger"
                )
            results.append(
                "PASS generation renewal retires unspent grants on both hosts; "
                "fresh authority remains one-use"
            )
            audited, first, generation = (uuid4().hex for _ in range(3))
            audit_db = work / "missing-archive" / "audit.sqlite3"
            check(["shield-renew", audited, first, "--audit-db", str(audit_db)], 0, b"")
            check(["shield-renew", audited, generation, "--previous", first], 0, b"")
            scope = f"{prefix}:{audited}:{generation}:{record_digest}"
            token = issue("required-audit", [scope])
            flags = ["--shield-run-id", audited, "--shield-generation", generation]
            launches = [
                [*arguments(host, path, token), *flags] for host in ("run", "run-js")
            ]
            for request in launches:
                denied = check(request, 2, b"")
                if b"required shield audit unavailable" not in denied.stderr:
                    raise AssertionError(f"Unexpected audit denial: {denied.stderr!r}")
            gap = json.loads(check(["shield-report", audited], 0).stdout)
            if (
                not gap["audit_required"]
                or gap["stopped"]
                or gap["last_audited_dispatch"] is not None
                or gap["audit_gap"]["occurrences"] != 2
                or gap["audit_gap"]["generation"] != generation
                or gap["audit_gap"]["reason"] != "required_archive_unavailable"
            ):
                raise AssertionError(f"Unexpected shield audit gap report: {gap!r}")
            audit_db.parent.mkdir()
            check(launches[1], 0, b"ready\n")
            replay = check(launches[0], 2, b"")
            if b"already spent" not in replay.stderr:
                raise AssertionError(
                    f"Unexpected audited replay denial: {replay.stderr!r}"
                )
            report = json.loads(check(["shield-report", audited], 0).stdout)
            dispatch = report["last_audited_dispatch"]
            if (
                dispatch["generation"] != generation
                or dispatch["outcome"] != "published"
                or report["unconfirmed_dispatches"] != 0
                or dispatch["scope_hash"]
                != hashlib.sha256(scope.encode("ascii")).hexdigest()
                or "ready" in json.dumps(report)
            ):
                raise AssertionError(f"Unexpected shield dispatch report: {report!r}")
            with closing(sqlite3.connect(audit_db)) as db:
                rows = db.execute(
                    "SELECT intent_id, run_id, generation, scope_hash FROM shield_dispatch_intents"
                ).fetchall()
            if rows != [
                (dispatch["intent_id"], audited, generation, dispatch["scope_hash"])
            ]:
                raise AssertionError(f"Unexpected archived shield intent: {rows!r}")
            results.append(
                "PASS required audit survives renewal, blocks both hosts during outage, "
                "and records redacted publication after recovery"
            )
        results.append(f"PASS {name}: both hosts returned {code} and {output!r}")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--work-dir", type=Path, help="Existing scratch directory outside the checkout"
    )
    args = parser.parse_args()
    with TemporaryDirectory(dir=args.work_dir) as directory:
        work = Path(directory).resolve()
        if work.is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("Select a scratch directory outside the checkout")
        verify(work)
