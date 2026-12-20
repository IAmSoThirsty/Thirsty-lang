# Defensive execution with `shield`

**Thirsty-Lang 0.9.24.** The first milestone implements a one-use stdout grant, voluntary surrender and a host stop at the dispatch boundary. The later milestones below extend protection to the worker process and additional effects. The unit of authority is one host-owned run and its descendants.

## Where the language stands

The reference interpreter already mediates sensitive operations through TARL. Importing a module grants no permission to use its sensitive operations. Caller and defining policies both constrain a call. The hardened configuration can verify signed, expiring authority and the host can require durable audit. The interpreter also has cooperative step, time and call-depth limits. [Security model](../SECURITY.md#default-deny) · [Execution limits and their boundaries](EXECUTION_CONTROL.md)

The ordinary governed Node host accepts a host-supplied subject label. The stdout shield uses a separate private channel to the same host-side TARL policy mechanism and requires a verified Ed25519 identity for publication. The Node artifact must match its adjacent source and the host-selected policy before execution. [Earlier Node qualification](operations/LANGUAGE_DEVELOPMENT_QUALIFICATION_20261118.md#governed-node-host-follow-up) · [Language features](FEATURES.md#12-statements)

## The first program

Suppose a status worker can tell another component that a report is ready. Its host permits one public record, exactly the six UTF-8 bytes `ready\n`, on stdout before a deadline. The worker can calculate locally. It cannot select a different recipient, disclose a report field, open a file, or issue another worker a fresh quota.

```thirsty
module report_status: governed
shield {
    pour "ready"
}
```

The first profile accepts a governed module containing exactly one top-level `shield`. Its block supports up to 64 statements: immutable integer locals with bounded addition and subtraction, `pour` of a fixed public string, and standalone `surrender()`. Each UTF-8 record including its newline must fit in 1,024 bytes. Calls, imports, nested blocks, external state and dynamic output are outside this profile. Local computation can finish with an empty grant. Builds that would lose governance reject the shield before emitting output.

### Running the first milestone

```sh
thirsty build report_status.thirsty --target js --policy stdout.tarl
thirsty run report_status.thirsty --policy stdout.tarl --authority-token worker.json --authority-key-file issuer.pub.json
thirsty run-js report_status.js --policy stdout.tarl --authority-token worker.json --authority-key-file issuer.pub.json
```

Use a host-selected policy such as `when authority_authenticated == true and action == "write" and target == "stdout" => ALLOW` followed by `when true => DENY`. The build manifest lists the possible effects and `build.shield.grants`. The issuer must review the source, block location, intended subject and exact output before signing a finite-expiry claim for an allowed scope with `AuthorityIssuer.issue`. Each scope binds the normalized source digest, one-based line and column, and the digest of the exact UTF-8 record. The host supplies the trusted issuer public key independently of the guest.

Each CLI invocation starts a fresh host run. For concurrent workers, create one `ShieldRun(source, site, verified_authority, binary_sink)` and pass it or a derived handle to each worker. On the reference host attach the TARL runtime, bind the same verified authority, then call `interpreter.interpret_shield(source, handle)`. On Node call `js_host.run_shield(artifact, policy_text, handle)`. A successful first publication produces exact bytes once. A denied publication exits the CLI with status 2. Surrender itself succeeds and subsequent dispatches through the surrendered lineage are denied.

The Node shield CLI exits with status 1 for worker startup failures, exceeded deadlines, unexpected worker exits, and invalid private-channel messages. The supervisor reports the reason without forwarding worker stderr. An embedded `js_host.run_shield` call returns status 1 for these transport failures.

An embedding host can call `stop()` from another thread. Its return acknowledges closure of admission for all handles sharing that run. Inspect `outcome` for `unused`, `in_flight`, `published` or `unknown`. A sink reporting a partial write or failure leaves the allowance spent. [Dual-host regression tests](../tests/test_shield_hosts.py) · [Installed CLI verification](../scripts/verify_installed_shield.py)

The issuer can also withdraw its key from the live verifier with `revoke_key(key_id)`. When that call returns, a pending write using the withdrawn key can finish only if the supervisor had already admitted it. Revocation can return while that write is still in the sink. Re-registering a key requires a freshly verified credential for a new shield run.

### One-use stdout grants across restarts (local development)

The development hosts share a durable spend ledger. When the two run commands above use the same signed grant, the first writes its record and the second exits with status 2 and empty stdout. Reversing the host order with a fresh grant gives the same result. Starting in another working directory or copying the credential does not restore a use.

By default, both hosts use `~/.thirsty-lang/shield/stdout.sqlite3`. A trusted operator can set `THIRSTY_SHIELD_STATE_DIR` to an absolute directory before launching either host. An embedding supervisor can pass the same directory as `ShieldRun(..., state_dir=directory)`. Keep this directory on a persistent local filesystem under the host's control. Every participating host must retain and use the same ledger. Separate ledgers, restored older copies, and hosts from the V0.9.1 release cannot enforce each other's spends. Uses made before upgrading have no ledger entry.

### Recovering a shield run with fresh authority

An operator can give a named run an active generation. Choose a fresh 32-digit lowercase hexadecimal ID for each generation, using the same method as for run IDs.

```sh
thirsty shield-renew RUN_ID GENERATION
thirsty shield-renew RUN_ID NEXT_GENERATION --previous GENERATION
```

Register the first generation before starting a recovery-managed run. After supervisor recovery, commit the renewal before allowing workers to publish. Issue fresh signed scopes with `stdout_grant(source, site, record, run_id=RUN_ID, generation=NEXT_GENERATION)` and pass `--shield-run-id RUN_ID --shield-generation NEXT_GENERATION` to either launcher. The embedding API takes the same values as `ShieldRun(..., run_id=RUN_ID, generation=NEXT_GENERATION)`. The signed scope binds the run ID, generation, source, site and exact record.

Both hosts consult the shared ledger immediately before dispatch. Renewal and admission serialize in that ledger. Grants for a retired generation lose admission even if they were unspent and their policy evaluation had already started. A write admitted before renewal can finish. Generation-bound grants share the same one-use ledger across host restarts. The ledger also requires a generation for grants presented under a managed run ID. Existing unbound grants serve their original independent scopes.

Retrying the same renewal is idempotent while its target remains active. An incorrect predecessor or a request to reactivate a retired generation fails. A stopped run ID stays closed and requires a new run ID for recovery. Preserve the trusted persistent ledger for this guarantee. Setup and renewal are trusted operator actions over the same control boundary as `shield-stop`.

### Stop from a separate process

In local development, the supervisor can choose a fresh ID for a run. Use 32 lowercase hexadecimal digits. For example, generate the ID with `python -c "import uuid; print(uuid.uuid4().hex)"` and pass it as `--shield-run-id ID` to either launch command above. From a second process using the same shield state directory, run `thirsty shield-stop ID`. For embedded hosts, pass `run_id=ID` to `ShieldRun` and call `stop_shield_run(ID, state_dir=directory)` from the operator process.

Exit status 0 acknowledges a committed stop. Both hosts deny new stdout admissions on that ID, even when a policy decision is already pending or the run starts after the stop. Previously admitted writes can finish. Stopping the same ID again succeeds, other IDs keep their existing admission rules, and a stopped ID must never be reused for a new run. The ledger is part of the operator trust boundary. Restrict it to trusted control processes and use the same persistent copy for every participant. A stop that cannot be committed returns an error. Local `snapshot()` reports in-process state. Process-tree termination is a separate milestone.

### Require shield audit

To require a durable audit record on both hosts, set the archive when registering
or renewing a run generation. A later renewal inherits the archive unless the
operator assigns another one. Run this from the trusted operator environment
using the same primary ledger as both hosts.

    thirsty shield-renew RUN_ID GENERATION --audit-db /trusted/audit/shield.sqlite3
    thirsty shield-report RUN_ID

Use a trusted local SQLite archive in a directory accessible to the host
supervisors. Keep the archive distinct from the primary shield ledger and its
SQLite sidecar files. The archive records a redacted intent before admission,
with the run and generation IDs, a scope digest, and a correlation ID. The
scope digest lets a reviewer match a known scope. The archive stores no stdout
text, signing credential, or authority token in these intent records.

Both hosts deny dispatch if the archive cannot confirm the intent. A denial
at this stage leaves the grant available and adds an audit gap to the primary
ledger when it is available. The independent stop and audit report use the
primary ledger directly, including when the archive is stalled or offline.
An intent can remain in the archive if a stop or renewal wins before admission.

The JSON report includes the current generation, stop state, most recent audit
gap and its cumulative count, the last audited dispatch, and the count of
admissions whose publication is unconfirmed. The
primary ledger records an actual admission with outcome `unknown` and advances it
to `published` after the adapter confirms the full write and flush. If the host
exits or cannot record that confirmation, the report can retain `unknown` and the
grant stays spent. Recovery requires an operator decision before repeating an
effect with an unknown outcome.

The ledger stores one SHA-256 digest per admitted grant, derived from the issuer's public key, the canonical signed claim, and the scope for the exact stdout record. Reformatting a token preserves its identity. For a new use of the same scope, issue a distinct signed claim, for example with a new validity window. Each run still has one output slot even when its credential contains several grants.

Preflight checks are provisional. Only dispatch consults and debits the ledger. Policy refusals and surrender before admission leave an unused grant available. At handoff the supervisor checks the live handle and issuer again and commits the spend before calling the sink. A failed or unconfirmed commit produces no stdout. A crash after commit can therefore lose a record. Retrying on either host cannot duplicate a record after a crash or partial write. [Restart and storage tests](../tests/test_shield_replay.py)

### Observe or stop a run after policy refusals (local development)

On the development branch, `run.snapshot()` returns an immutable view of `outcome`, `stopped`, `policy_refusals`, and `policy_refusal_limit`. Reading the snapshot neither evaluates policy nor writes to stdout. It contains only run state, with no record contents or credentials.

The default limit, `None`, counts refusals and leaves a valid grant available. An embedding host can set a positive signed 64-bit limit when creating the run, for example `ShieldRun(source, site, authority, sink, policy_refusal_limit=3)`. The third live refusal then stops every handle sharing that run, including handles used by the other host. A separate run keeps its own count.

A refusal counts when policy denies or raises during a check or dispatch and the handle is still live in that run. The counter saturates at `2**63 - 1`. Invalid records, invalid credentials, and results arriving after surrender, stop, or admission in that run add nothing. The Node host rechecks the worker and its deadline when the policy callback returns or raises. A closed channel cannot charge a sibling. The cutoff prevents a pending approval from publishing. An admitted write can finish, with its outcome reported as `published` or `unknown`.

## Opaque inputs and recipient-specific release

An embedding supervisor can supply a bounded UTF-8 record under a literal input
name. Inside a sealed shield, `sealed_input` refers to that record without
loading the bytes into the guest. An immutable alias preserves the reference.
Use `release_to` with a literal recipient and one of those references.

```thirsty
module report_status: governed
shield {
    drink report = sealed_input("status")
    drink alias = report
    release_to("reviewer", alias)
}
```

The compiler resolves these references before execution. The reference and
Node guest receive no record bytes. The Node request contains only the two
public selectors, and the host returns an acknowledgement. Protected
references cannot be printed, used in arithmetic or conditions, placed in a
collection, returned, or passed to a general callable. A shield input name or
recipient is 1 to 64 lowercase ASCII characters, begins with a letter, and
can contain digits, hyphens and underscores. Treat names as public metadata.
`stdout` is reserved for literal public records.

### Configure a release

In the trusted supervisor, create a `ShieldInput` for each record and register
a run and generation with `renew_shield_run`. `ShieldInput` generates a private
random nonce. Retain the same immutable bytes and nonce in trusted storage if
you need to recover the same grant after restart. Issue the claim using
`release_grant(source, site, "status", "reviewer", value, run_id=run_id,
generation=generation)`. The exact scope binds source, block, run, generation,
input name, recipient and the privately salted record commitment. The scope
contains neither the plaintext nor the nonce. Use the usual independently
trusted Ed25519 verifier.

Supply `inputs={"status": value}` and `recipients={"reviewer": reviewer_sink}`
to `ShieldRun`, alongside the same run ID, generation and trusted state
directory. The supervisor selects and is responsible for binding each name to
the intended recipient's binary sink. The guest cannot open or select a
filesystem or network destination. Release writes the original bounded UTF-8
record with its trailing line feed. The host does not pass the contents to TARL.
For this example, the policy is:

```tarl
when authority_authenticated == true and action == "release" and target == "shield-recipient:reviewer" => ALLOW
when true => DENY
```

On reference, attach that policy and verified claim to the interpreter as for
stdout, then use `interpret_shield`. On Node, build the source with the policy
and use `js_host.run_shield` with the configured handle. The command-line
launchers provide a stdout sink. Recipient routing is configured through the
embedding API. The build manifest lists the input and recipient selectors and
the required TARL capability.

The release uses the same single publication slot per live supervisor,
surrender, operator stop, generation checks, required audit, and durable
one-use admission as stdout. A rejected policy or unavailable required archive
leaves the grant unspent. If the sink cannot confirm the whole record and its
flush, the grant stays spent with an unknown outcome. Keep the nonce, record
and recipient adapter under the supervisor's control. The profile provides no
general-purpose label propagation or OS isolation.

## Read-only shield file input

A managed shield can capture one approved UTF-8 file as an opaque value.
The compiler keeps the path and bytes in the supervisor. A local alias
retains the opaque reference. The entry point can then release the captured
bytes to a receiver with a separate grant.

```thirsty
module input_report: governed
shield {
    drink orders = sealed_file("orders")
    release_to("report-worker", orders)
}
```

Configure `ShieldFile(root, relative_path, expected_sha256, max_bytes=...)`
from `utf.thirsty_lang.shield_files` in the trusted embedding supervisor.
Pass `files={"orders": spec}` and the desired recipient mapping to
`ShieldRun`. Choose an absolute filesystem root and a confined relative
path. The existing held-file adapter opens the exact path read-only from its
filesystem anchor and refuses links, non-regular files and spelling
changes. The maximum byte ceiling is 1 MiB. The expected digest is the
SHA-256 of the exact original bytes, including any line endings. The
supervisor accepts only correctly decoded UTF-8, and release preserves those
original bytes. The guest sees only the alias, not the path, bytes or nonce.

An issuer approves the reviewed configuration and source with
`file_read_grant(source, site, "orders", spec, run_id=run_id,
generation=generation)`. To permit delivery, also issue
`file_release_grant(source, site, "orders", "report-worker", spec,
run_id=run_id, generation=generation)`. The signed scopes bind the capture
bounds and expected contents through the specification's private nonce.
Retain the same nonce for recovery of unspent grants. TARL must allow
`read` on the exact host-computed `spec.read_target`, then independently
allow `release` on `shield-recipient:report-worker`. An additional
reference-host PathGuard uses its usual canonical path context.

The shield commits the read spend before opening the file. A capture has
its own live slot, distinct from the single publication slot. Policy or
required-audit refusal preserves the relevant grant. A failed read or digest
check leaves the read spent and records `withheld`. A successful capture
records `captured`. The operator's audit report provides
`last_audited_file_read` and `unconfirmed_file_reads` alongside publication
observations. A crash before a confirmed outcome can leave it `unknown`.
Stop closes new admissions, including release after a capture. An admitted
native read can finish while stop is in effect.

The recipient's binary sink can forward the approved snapshot into the
packaged data-report application. That downstream program continues to use
its ordinary policy for JSON input and report output. The build manifest
lists the symbolic file name and exact recipient. Operator path
configuration and credentials remain in the embedding API.

## Bounded peer-report inbox

A sealed shield can submit a suspected incident to a designated supervisor.
The supervisor receives a review item. The report gives its sender no control
over the named peer or the peer's run. A decision to contain a peer requires
its own operator action or corroborated host policy.

```thirsty
module reporter: governed
shield {
    report_peer("reviewer", "worker-b", "resource-pressure", "0123456789abcdef0123456789abcdef")
}
```

The arguments are literal supervisor, peer and incident-code names followed
by an opaque reference of exactly 32 lowercase hexadecimal digits. Names use
the same bounded ASCII format as release selectors. The host attaches the
verified issuer and reporter subject. The worker cannot supply those fields,
include free-form details, or attach evidence bytes. An evidence reference is
a lookup ID for the reviewer's own trusted store. The shield never opens or
resolves it.

Register a managed generation and sign the exact selectors using
`report_grant(source, site, ReportSelectors(supervisor, peer, code,
evidence_ref), run_id=run_id, generation=generation)`. Import
`ReportSelectors` from `utf.thirsty_lang.shield_reports` and `report_grant`
from `utf.thirsty_lang.shield`. The scope binds the source, block, run,
generation and all four selectors. The supervisor also selects the single
destination when starting the host. Pass `report_supervisor="reviewer"` to
`ShieldRun` when embedding, or `--shield-supervisor reviewer` alongside
`--shield-run-id`, `--shield-generation`, the authority token and trusted key
when running from the command line. Both hosts require a TARL report policy.
For example:

```tarl
when authority_authenticated == true and action == "report" and target == "shield-supervisor:reviewer" => ALLOW
when true => DENY
```

From the trusted operator environment, using the same shield state directory:

```sh
thirsty shield-inbox reviewer
thirsty shield-ack reviewer REPORT_ID
```

The inbox lists unacknowledged rows in admission order, up to 32. Acknowledging
the same retained report again succeeds. Reports expire after 24 hours, and
inbox activity removes expired rows. Acknowledged rows still count toward
the rate and retention limits. The ledger admits at most four reports per
verified issuer key ID and subject in 60 seconds, 32 pending reports per
supervisor, 256 pending reports across the ledger and 1,024 retained rows.
The directory permissions protect reading and acknowledging reports.

Report insertion and one-use spending commit in the same transaction. Both
hosts check stop, surrender, generation, and required audit before that
commit. A full inbox or unconfirmed required audit prevents insertion and
preserves the grant. A report uses the run's publication slot. It is never
sent to stdout. A successful queue admission makes the record available for
review. It does not certify the allegation, its evidence, or follow-up.

## Review widening of a disclosure policy

Compare the previous and proposed shield policies before approving a change
to a release recipient or a report supervisor. The comparison considers
both shield disclosure actions, `release` and `report`. It uses the
authenticated host context shape, with the same value for `authority`
and `authority_subject`, and the exact recipient name grammar.

```sh
tarl disclosure compare previous.tarl proposed.tarl --json > review.json
tarl disclosure replay previous.tarl proposed.tarl review.json --json
```

For example, suppose the original rule allows the target
`shield-recipient:reviewer`. If the proposed rule adds
`shield-recipient:auditor`, the comparison can capture a concrete
authenticated context for which TARL changes from `DENY` to `ALLOW`.
`ESCALATE` to `ALLOW` is also a widening. The witness records the target,
synthetic policy context, both verdicts and rule indexes, and the
hashes of the exact policy sources and effective schemas. Replay
re-checks those bindings and recomputes the two decisions through the
TARL runtime.

The supported profile covers Boolean expressions, string equality and
inequality, literal membership, `IS_TRUE`, and `VALUE_OR` on the
modeled host fields. It also recognizes literal grant-name membership.
The comparison evaluates one representative of each distinguishable
class under these rules. It includes a valid alternate recipient and
representatives of possible relationships among the subject, action,
and target. Pass `--baseline-schema FILE` and `--candidate-schema FILE`
if the corresponding hosts use explicit schemas. Replay takes the
same options. Rules that need an unsupported expression, policy
composition, temporal behavior, or more cases than the review budget
produce an unverified result.

`compare` exits 0 when it finds no added `ALLOW` in the supported
profile, 2 for a reproduced widening witness, and 3 when it cannot
verify the profile. `replay` exits 0 when the recorded widening
reproduces and 1 for invalid, stale, or mismatched evidence. Invalid
input files also return 1.

This reviews one policy decision boundary. The context carries
synthetic identities and grants for offline evaluation. Actual shield
delivery still depends on signed credentials, the configured recipient,
and live shield admission. Replay performs only policy evaluation.

## Design for later milestones

The following design extends the implemented shield profile to other workers, effects and recovery paths.

### Authority follows the work

- At compile time, compute the possible effects of supported calls and reject a known operation outside the block's declared upper bound. Dynamic calls in the initial subset require a verified effect bound. At runtime, the existing capability broker still decides each operation against the live policy, caller, defining scope and grant.
- Bind a grant to an authenticated principal, run, operation, destination, expiry and revocation generation. Deriving a child grant can only narrow those fields and its remaining allowance. Aliases, callbacks and child tasks share the parent's remaining budget. An escaped callback retains its restrictions. A peer assistant needs an explicit grant for its own identity. Forwarding a decision receipt confers no permission.
- Keep grant state in a trusted host supervisor shared by every worker in the run. The ordinary Node host starts a fresh helper process for a request. The shield host keeps the grant in the embedding supervisor. A use counter stored there or in guest JavaScript could reset between writes. Route guest output through a private channel to the supervisor. Only the supervisor's adapter can publish externally. Loss of that channel closes access to effects.
- For `pour`, check the destination before evaluating its argument. Bound evaluation and encoding, count UTF-8 bytes including the newline, and check the allowed content, live authority and remaining quota at dispatch. Serialize reservation and release to the adapter with stop and revocation. On a normal run one of two concurrent spends of a one-use grant can succeed. If the adapter may already have emitted bytes when it fails, keep the use spent and record an unknown or partial outcome.

### Protect the data and the host

The first shield permits a fixed public message. General reports need **information-flow labels**. A private value should retain its classification through aliases, containers, `Any`, formatting, errors and branches selected by private data. Check the classification at every supported destination, including `main`, diagnostics and inter-agent messages. A host-authorized release can permit a specific result for a specific recipient. Validating an input's shape leaves its disclosure rules intact. Reject unsupported flows in the protected subset. Timing and other covert channels need a separate threat model.

Bound the work the defender pays for. Enforce a global admission limit before allocating per-principal state, then separate queues and budgets for authenticated principals. Cap input size, queued requests, diagnostic bytes and audit storage. Coalesce repetitive denial telemetry within a fixed window. Effects requiring an individual durable audit record still need that record before dispatch. Reserve capacity for operator commands and other admitted workloads. Repeated denied requests should consume a bounded share of the host and make zero progress toward the protected effect.

Run untrusted workers under OS-enforced process-tree limits for CPU, memory and wall time. Constrain inherited handles, filesystem access and network egress so effects pass through the supervisor. Charge descendants to the same ceiling. Qualify each platform independently before offering this containment profile there. The trusted computing base includes the supervisor, OS isolation, policy and credential verification, and effect adapters.

### How an agent protects itself and a peer

An agent that detects a fault in its own work can surrender a grant over its authenticated control channel. Surrender is always available to the holder, including when ordinary effect admission is saturated. The supervisor revokes that grant and grants derived from it, using the same ordered dispatch boundary and acknowledgement as an operator stop. Previously dispatched work is accounted for. Ancestor grants and independent sibling or peer grants remain usable. The worker cannot reissue what it surrendered.

An agent that observes a possible fault in a peer can use a separately granted reporting channel to one designated supervisor. The host supplies the reporter identity and admits only authorized incident codes and opaque evidence references the recipient may see. Bound message size, rate, queue depth and retention. Treat reporting as disclosure even when a report contains only metadata. A report opens a review. Containing the peer requires an independent operator decision or a host policy that corroborates the report with trusted observations of that peer. A human can inspect the reason for containment and authorize recovery.

### Protecting the code the agents run

A maintenance agent can prepare a patch in a private draft. Updating the protected codebase requires a separate promotion grant held by a reviewer or release operator independent of that worker. Bind approval and test evidence to the exact base revision and candidate bytes. At promotion, recheck both digests and the live grant before changing the protected revision atomically. A stale review or a failed update leaves the last approved revision available. The draft worker has no write authority over the supervisor, its policy or its signing keys.

### Qualify promotion in a disposable source store

`tarl source-store` qualifies the draft and promotion authority boundary in
a local database managed by a trusted operator. A source snapshot is a bounded
JSON map from portable relative paths to UTF-8 text. The canonical snapshot
digest binds the names and exact file text, including line endings. The
store starts with one approved revision.

```sh
tarl source-store init disposable.sqlite3 --snapshot initial.json --policy store.tarl --draft-issuer draft.pub.json --review-issuer review.pub.json
tarl source-store head disposable.sqlite3 > base.json
tarl source-store draft-grant base.json
tarl source-store stage disposable.sqlite3 --base base.json --snapshot draft.json --claim worker.json
tarl source-store inspect-draft disposable.sqlite3 DRAFT_ID
tarl source-store promotion-grant review.json
tarl source-store promote disposable.sqlite3 --review review.json --claim reviewer.json
tarl source-store head disposable.sqlite3 --include-source
```

The operator selects two independent Ed25519 authority issuer keys and a
TARL policy at initialization. Keep the private keys outside the store.
The draft issuer signs the scope printed by `draft-grant` for the worker
with a finite expiry. `stage` stores an immutable copy and returns its draft
receipt. The existing head still serves the previous bytes.

The reviewer checks the stored candidate and records a review document with
the exact draft receipt in the `draft` field. Its `checks` field lists
distinct entries with a `name`, `passed` set to `true`, and
`receipt_sha256` for the corresponding test evidence. The promotion issuer
signs the scope printed by `promotion-grant` for the independent reviewer
or release operator. Use the usual `AuthorityIssuer.issue` API for both
claims. The reviewer is responsible for running or verifying the tests and
retaining the check receipts.

TARL admits the `draft` and `promote` actions separately on
`shield-source:STORE_ID`. Its context includes `base_revision`,
`base_digest`, `candidate_digest`, `draft_author`, and `review_digest`.
The store pins the policy and public keys. The final transaction verifies
the live credential, receipt, candidate bytes, and the exact current base,
then records the one-use spend, approved revision, and reviewer decision
before advancing the head. A previous revision ID stays stale even if its
bytes are restored in a later revision. `source-store halt` closes both
admission lanes from the operator process.

The fixture is limited to 64 files and 1 MiB per snapshot, 64 drafts, and 64
revisions. Directory permissions protect configuration and storage. Use a
trusted process to receive worker requests and hold the database. Promotion
in this profile updates only the disposable store's revision pointer. Work
trees, checkout, deployment, and execution require separate integration.

## Human stop and recovery

1. An authorized operator can stop a specific run over a separate control channel. A host policy may also contain a run on a hard limit or a specified event. An ordinary denial affects the requested operation. Fleet-wide shutdown requires separately authorized scope.
2. The supervisor closes admission and revokes the run and descendant grants before acknowledging **effects stopped**. This acknowledgement means no new dispatch can pass the supervisor boundary. Already dispatched operations can still finish. Kill the worker tree, close its handles and report **workers stopped** only after the host confirms termination. If a worker or adapter cannot be accounted for, surface that uncertainty to the operator.
3. Stopping remains available when the audit store is full or offline. Mark the audit gap. Give the operator a redacted account of the affected run, reason, last dispatch, known outcomes and outstanding uncertainty. Recovery requires an authorized new run with fresh grants. A crash or restart must invalidate old run generations before any publisher comes online. Never automatically repeat an effect whose outcome is unknown.

## Qualification before enabling a profile

Use synthetic data, a controllable clock and an observable local sink. Keep tests of the actual installed runners alongside deterministic tests of the supervisor. These are proposed acceptance criteria.

| Property | Experiment and required observation |
| --- | --- |
| Least privilege works for humans and agents | Run the status program with the intended grant. Observe exactly `ready\n`. Repeat with a different principal, changed artifact, expired grant and ungranted destination. Observe zero bytes and a specific denial. |
| Authority cannot multiply | Give two callbacks in different workers aliases of the same one-use grant. Release them together. Observe one publication, one denial and one debit across the entire parent budget. A sibling with its own grant can still publish. |
| An agent can withdraw and warn safely | Surrender a worker's grant while a child holds a derived grant. Attempts through both fail after acknowledgement. Verify that a sibling still publishes. With a separate reporting grant, deliver one authorized incident to its designated supervisor. Oversized or excess reports are refused. The reported peer keeps its grants until an independently authorized decision contains it. |
| Private data stays with its intended recipient | Run twice with different synthetic private values. Try direct output, a collection, an error and a branch that selects a public-looking message. Compare the bytes and event counts at each public sink across runs. They must be identical. Check separately that a specifically authorized release reaches only its recipient. |
| A worker can propose a fix without installing it | In a disposable source store, have the draft worker request promotion and observe no change. Approve a specific base and draft with a distinct principal. Change one byte in the draft or advance the base and verify refusal. Promote the exact reviewed pair in a fresh fixture and verify the protected revision's digest. |
| Stop wins at a defined point | Hold a request immediately before dispatch, acknowledge stop, then release the hold. Observe zero dispatches. On a fresh run, hold the adapter immediately after dispatch and stop again. Observe one accounted-for in-flight operation. Crash at each boundary and verify recovery produces no duplicate. |
| Denial is affordable | Offer 10,000 small requests from one synthetic tenant to a queue configured for 16. Measure queue high-water mark, retained bytes and audit growth against configured caps. A second tenant completes its status check. Retain stop latency and termination times under the same load. |
| An authorized person can actually intervene | With the worker busy and the archive unavailable, issue stop from outside the worker. Verify revocation, process-tree cleanup, sibling progress and an intelligible audit-gap notice. Set the stop deadline with the operator before the run and publish measured worst-case latency on each supported platform. |

Measure the cost to the defender, the work an untrusted run can complete, and how long an operator needs to contain it. Those measurements support a claim about the system even when an abusive caller keeps trying indefinitely.

## Delivery order

1. **Included in 0.9.1.** The reference and Node hosts support the one-use stdout shield, fixed public literals, authenticated host grants, a shared budget, effect bounds, voluntary surrender and stop at dispatch. The first profile admits no file, network or process operations.
2. **Local development.** The hosts can count policy refusals, stop a shared run at a configured limit, reject a spent stdout grant after a restart, and stop stdout admission for a selected run from a separate operator process. Trusted operators can also replace a run generation, invalidate its unspent grants, and require durable audit before dispatch. Operator stop remains available during an audit archive outage when the shield ledger is available. OS worker isolation is a later milestone.
3. **Local development.** The managed shield supervisor supports opaque release, a bounded peer-report inbox and a held read-only file adapter for the packaged data-report workload on both hosts. The offline disclosure comparison emits a runnable witness when a supported rule change widens access. Each added adapter needs its own bounds, cancellation behavior and outcome tests.
4. **Local development.** The disposable source store qualifies draft and promotion grants with separate issuer keys, exact reviewed content, and atomic revision and spend updates.
