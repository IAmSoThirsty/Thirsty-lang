# Thirsty-Lang local V0.9.0 release baseline

Recorded 18 November 2026. Scope: align the existing local `master` with the published PyPI V0.9.0 release, preserve development work, and stop before the next development stage. No remote branch, website, or PyPI publication was performed.

## Authoritative baseline

- Release: `thirsty-lang==0.9.0`.
- Published package: <https://pypi.org/project/thirsty-lang/0.9.0/>.
- Website: <https://www.thirstysystems.com/thirsty-lang> returned HTTP 200 and explicitly contains `0.9.0` / `v0.9.0`.
- Verified release tag: `pypi-release-v0.9.0`.
- Release commit and new local `master`: `b09bbfc3dda4654cca2e9872423460667eed9498`.
- Previous local `master`: `60f226a69059b5803b0035f037d09e6f7f9c45a2` (V0.8.6).
- Local `master` advanced five commits by a guarded fast-forward. No history was rewritten.

The earlier `pypi-v0.9.0` trigger tag points to `75c3e7143cf65ecb5aef117722bf5a571131435b`, the first publication attempt. It was preserved and was not used as the published release baseline.

## Local checkout locations

| Surface | Location / ref | Observed state |
| --- | --- | --- |
| Published-release checkout | `T:\01-Projects\thirsty_lang_exploration_0754-v0.9.0-master` | Clean checkout of local `master`, V0.9.0 at `b09bbfc` |
| Existing development checkout | `T:\01-Projects\thirsty_lang_exploration_0754` | Remains on `codex/function-expansion-pack` at `e888a847b079048ba29b78a39b8e5ddfebed86ce`; all 32 saved modified/untracked source/document/test file hashes preserved |
| Existing Copilot checkout | `T:\copilot-worktrees\thirsty_lang_exploration_0754\iamsothirsty-bookish-spoon` | Remains on `iamsothirsty-sync-and-fix-release` at `9afa7682c781170b402cc8302fffa621c1802c54` |
| GitHub default branch | `master` | Live remote still at `60f226a`, V0.8.6; separate follow-up work, not blocking the requested local alignment |
| GitHub `main` | `bffd3d758e051914a48d47a1e8ef5cb31b9b9c10` | Separate older web-site commit; preserved |

The release checkout is a linked worktree of the same repository, not a new repository or imported project. There was no local `main` branch. The existing local `master` was updated. The stale local `github/HEAD` symbolic ref was corrected from `github/main` to `github/master` after checking the live GitHub symbolic HEAD. Local `master` retains its `tp/master` upstream and is five commits ahead because no push was requested.

## Release identity and validation

Downloaded both V0.9.0 distributions directly from the URLs in PyPI's version-specific JSON metadata. Their SHA-256 values match that metadata:

| Artifact | SHA-256 |
| --- | --- |
| `thirsty_lang-0.9.0-py3-none-any.whl` | `ef29aa20611b175957e5e4b6998933b5bd17c36b668e13095f766c443d9c259d` |
| `thirsty_lang-0.9.0.tar.gz` | `d5a0fc4f7efe9938d443613c4932c59f4efe9da85704c36dbae49ce39e47ef85` |

- All 55 wheel payload files match the release commit's source blobs byte for byte.
- All 142 tracked source-distribution files match the release commit byte for byte. The other eight files are generated package metadata (`PKG-INFO`, `setup.cfg`, and egg-info entries).
- Confirmed Python imports `utf.thirsty_lang` from the release checkout and reports `0.9.0`.
- CLI output: `Thirsty-Lang 0.9.0`.
- Targeted tests: **100 passed in 5.79 seconds** across production acceptance, CLI build, process/HTTP standard library, and standard library integrity.
- Release checkout `git diff --check` and clean-status checks passed.
- Original development HEAD, branch, and the 32 recorded modified/untracked file hashes were checked before and after integration.
- Independent reviewer `/root/review` approved artifact identity, ancestry, preservation, and the local-only integration. Windows `core.autocrlf=true` explains expected checkout CRLF conversion; Git blobs match the published files exactly.
- Full test suite and production readiness were not asserted; this task establishes release identity and a local baseline.

## Reproducible commands

Run from the original repository unless a command specifies another directory:

```powershell
git status --short --branch
git branch -avv
git worktree list --porcelain
git show pypi-release-v0.9.0 --no-patch --format=fuller
git ls-remote github HEAD refs/heads/master refs/heads/main refs/heads/codex/function-expansion-pack 'refs/tags/*0.9.0*'
.venv\Scripts\python.exe .tmp\release-baseline-20261118\inspect_release.py
git merge-base --is-ancestor master 'pypi-release-v0.9.0^{commit}'
git worktree add --detach T:\01-Projects\thirsty_lang_exploration_0754-v0.9.0-master 'pypi-release-v0.9.0^{commit}'
```

The inspection script was executed before integration and saved the original preservation manifest. Do not rerun it to replace that historical manifest; inspect its saved JSON or use a new evidence directory for a new run.

Targeted tests were run with the original project's existing Python environment, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the release checkout's `src`, and `TEMP` / `TMP` set to the original repository's evidence directory. From the release checkout:

```powershell
T:\01-Projects\thirsty_lang_exploration_0754\.venv\Scripts\python.exe -m utf.thirsty_lang.cli --version
T:\01-Projects\thirsty_lang_exploration_0754\.venv\Scripts\python.exe -m pytest tests/test_production_acceptance.py tests/test_cli_build.py tests/test_process_http_stdlib.py tests/test_stdlib_integrity.py -q -p no:cacheprovider --basetemp=T:\01-Projects\thirsty_lang_exploration_0754\.tmp\release-baseline-20261118\pytest-release
```

After independent review and runtime validation, integration used an explicit expected-old-ref comparison, an ancestry check, a clean-candidate check, and these commands:

```powershell
git update-ref -m 'Align local master with verified published PyPI 0.9.0' refs/heads/master b09bbfc3dda4654cca2e9872423460667eed9498 60f226a69059b5803b0035f037d09e6f7f9c45a2
git -C T:\01-Projects\thirsty_lang_exploration_0754-v0.9.0-master switch master
git remote set-head github master
```

## Evidence and remaining scope

Detailed package metadata, downloaded release artifacts, preservation manifest, website responses, verification script, role sequence, and execution receipts are under `.tmp\release-baseline-20261118` in the original repository. This directory is ignored by Git. The durable human-readable record is this file.

The required orchestration run is `run-20261118T092457-759854d4` under `T:\02-Config\agents\runtime`. Its independent review node used the actual `/root/review` agent identity.

Edition XXII prompt lexical check executed: `NOT_VERIFIED`, 0% coverage across 59 unique tokens, with no authentic Merriam-Webster corpus supplied. This is an evidence limitation, not a claim that a dictionary lookup occurred. A first folder-binding preview reported that Edition XXII was not installed in this repository; the standalone planner successfully generated the task sequence without installing infrastructure or changing repository instructions.

Remaining classifications:

- Local `master` V0.8.6 mismatch: **fixed now**.
- Stale local `github/HEAD`: **fixed now**.
- Remote GitHub default branch V0.8.6: **requires separate follow-up work**, outside the requested local-only update.
- Later development commits and uncommitted work: **not blocking current task**; preserved separately and not relabeled as the published V0.9.0 release.
- Initial website request without a normal User-Agent received HTTP 403: **fixed now** for read-only verification by retrying with a standard User-Agent; HTTP 200 and V0.9.0 recorded.
- No next-stage implementation was started.
