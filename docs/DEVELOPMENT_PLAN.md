# Priority corrections and General Purpose Language

Updated 2026-12-15 for Thirsty-Lang 0.9.25. This edition includes M3.1–M3.5
sequence, type and governance work and M4.1 reference execution controls.
It adds runtime checks on typed mutable aliases, the local TSCG-B v1 text-frame
module, the packaged data-report example, the governed Node host and the
one-use signed stdout shield. The remaining general-purpose and isolation
milestones are listed below.

The [implementation qualification](operations/LANGUAGE_DEVELOPMENT_QUALIFICATION_20261118.md)
records the installed language and Node checks. The [shield contract](DEFENSIVE_COMPARTMENTS.md)
defines the implemented profile and its follow-up milestones. Historical
verification records retain their original commit, package version and results.

## Authority, order, and completion evidence

The user authorized implementation after a read-only repository investigation
and full-suite baseline. The user then directed that robotics and swarm features
stay on the back-burner until priority fixes and the general-purpose language
are implemented. Implementation is local to this repository. In November the owner authorized a
wire-compatibility comparison with the ThirstForged Conclave. Its installed
codec and representation adapter supplied comparison results. Thirsty-Lang
continues to use its own codec.

The order is: correct unsound behavior, deliver a useful general-purpose
foundation, verify it, then expand language coverage. Robotics is deferred.
The governing product objective is a **Governance First Language, Security
Default**: ordinary computation must remain useful while mediated effects
require authority from the host's explicit policy. Source headers and imported
code must not silently remove that boundary. Legitimacy depends on executable
contracts, accurate limitations, reproducible evidence, and sustained language
usefulness; it cannot be established by feature labels or a rename.
Passing tests demonstrate the tested behavior; they do not establish a universal
security theorem, independent acceptance, deployment, or parity with Python.

Baseline evidence: 1497 passed, 1 Windows platform skip, 22 subtests passed,
90.30% coverage; Ruff, Black, mypy, and dependency consistency passed. These are
the baseline results, not the results of this implementation. Final verification
is recorded separately in `operations/IMPLEMENTATION_VERIFICATION.md`.

The completed 0.9.0 release is recorded in
`.tmp/release-0.9.0-20260906/published/release-receipt.json`, with verified commit
`b09bbfc3dda4654cca2e9872423460667eed9498`. The receipt records 1986 passed,
1 skipped, and 22 subtests passed locally with 91.86% coverage; Linux Python
3.11 and 3.12 each recorded 1986 passed, 1 skipped, and 22 subtests passed with
91.77% coverage. The public wheel and sdist hashes matched the workflow build,
and all 54 wheel Python files matched both repository and sdist source.
The recorded [release workflow](https://github.com/IAmSoThirsty/Thirsty-lang/actions/runs/34053055171)
and [CI run](https://github.com/IAmSoThirsty/Thirsty-lang/actions/runs/34053057407)
completed successfully. This is recorded release evidence, not a fresh online
check or validation of subsequent edits. The receipt's clean tree and zero
ahead/behind observations describe that release checkpoint.

## Correction register

Each entry includes the failure, the correction, a consequence to test, and a
regression surface. “Implemented” means present in this working tree; the final
verification record determines whether integration passed.

| ID | Fault and correction | Consequence / regression obligation | State |
|---|---|---|---|
| C01 | Structural convergence renamed free variables and could erase meaning. Rename supported local binders only; preserve free names, scopes, and expression structure. Closures, imports, and other binding forms retain exact names. | Incorrectly resolved shadowed names, changed free inputs, and truncated block hashes must not gain proof. `test_shadow_soundness.py`. | Implemented |
| C02 | Symbolic arithmetic diverged from interpreter remainder/assignment/error semantics and generalized untyped Int assumptions. Match supported scalar semantics and report assumptions; conditional results do not become unconditional PROVEN admission evidence. | Negative divisors, zero, type domains, and exceptional paths. `test_shadow_soundness.py`. | Implemented |
| C03 | File imports could detach restrictions or preserve stale authority. Share policy/authority/hardened/path/lock state across imported interpreters and closures. Resolve relative imports from the importing file. | Revocation after import, imported top-level effects, nested imports, and path escape. `test_execution_boundaries.py` and import threat tests. | Implemented |
| C04 | SQLite query could perform writes through read permission. Use a deny-by-default SQL authorizer, disable statement caching, and serialize authorization through fetch. Deny attach/detach/extensions. | CTE writes, PRAGMAs, functions, parameters, and connection reuse. `test_stdlib_integrity.py`. | Implemented |
| C05 | Pure mode rejected surface I/O but allowed aliased/imported effects. Carry a scoped pure-execution context through calls and callbacks. | Effectful callbacks, clock/randomness, aliases, and nested calls; no restriction leakage after an exception. `test_execution_boundaries.py`. | Implemented |
| C06 | Lock hashes bound labels instead of executable bytes. Lock v2 binds manifest, all inventoried local sources, runtime source, and Python version; verify the exact bytes consumed. | Tampering, added imports, stale runtime, empty graphs, and duplicate lock keys. Legacy locks fail and require explicit regeneration. `test_stdlib_integrity.py`, `test_cli_execution_integrity.py`. | Implemented |
| C07 | Crypto helpers used concatenation digests/default keys as signatures. Use HMAC-SHA256, constant-time MAC comparison, explicit Ed25519 keys, and OS randomness. | Old values are not accepted as new signatures; tests use standard-library/cryptography verification. `test_stdlib_integrity.py`. | Implemented |
| C08 | TSCG canonical text lost grouping and admitted collisions. Preserve precedence and associativity; reject invalid AST operators. | Parse/canonicalize/parse must preserve both groupings for each operator pair. `test_tscg_canonical_integrity.py`. | Implemented |
| C09 | Checker coverage did not match executable expressions/statements. Traverse nested bodies and check declaration, assignment, and callable paths. | Unknown names and invalid statements inside previously missed constructs must fail; valid recursive functions remain usable. `test_execution_boundaries.py`. | Implemented; static typing remains deliberately partial |
| C10 | Reserved declarations/security syntax could succeed without semantics. Implement nominal enums and typed structs; explicitly reject unsupported interfaces and shield/detect/defend/sanitize/armor forms. | Existing programs using placeholders now receive a diagnostic. Do not claim protection from parsing a keyword. `test_execution_boundaries.py`. | Implemented |
| C11 | Build targets dropped statements, coercions, and unknown expressions. Validate supported target subsets; reject unsupported programs before emission; test JS against interpreter results. Bind browser runtime source. | Integer precision, zero division, remainder, truthiness, names, arity, unsupported control flow, and source injection. Compiler integrity tests. | Implemented subset; broader compiler is planned |
| C12 | Networking returned success without an OS operation. Implement bounded TCP/UDP handles and explicit accept/send/receive/close, verified on loopback. | Timeouts, refusal, truncated datagrams, partial UTF-8, handle exhaustion, and cleanup. `test_network_stdlib.py`. | Implemented; numeric IP addresses only |
| C13 | Serialization and builtins silently changed types or returned fake fallback values. Use tomllib, validated TOML output, an explicit YAML subset, and argument errors. Repair assert_raises. | Round trips, unsupported values, duplicate fields, and callbacks that do not raise. `test_stdlib_integrity.py`. | Implemented |
| C14 | Thread timeouts could leave analysis running. Replace sampling execution with a bounded scalar AST evaluator and abstain on unsupported input. | Source, depth, step, scalar-size budgets; no arbitrary host callbacks; absent invariants are INAPPLICABLE. `test_shadow_soundness.py`. | Implemented for Shadow analysis |
| C15 | Docs disagreed with context normalization and feature enforcement. Align active contracts, record migrations, regenerate the source-bound manual. | Preserve historical failure/release evidence, verify current PDF digest and rendering. PDF contract suite. | Implemented documentation update |
| C16 | Repository-local PSIA and governance server prototypes manufacture success/pattern-based verdicts without an authority pipeline. Isolate from released language claims and document missing evidence/dependencies. | Do not promote prototype health, signatures, or automatic ALLOW to trusted authority. | Requires separate follow-up work; not a language dependency |
| C17 | Required auditing could silently accept a missing archive or skip persistence on decision-only evaluation. Deny when persistence fails, persist each required decision, and expose CLI audit options. | Disk failure must prevent an effect; independently opened writers must extend one chain. `test_audit_requirements.py`, `test_cli_execution_integrity.py`. | Implemented |
| C18 | A source pass alone does not prove package or release identity. Verify full tests/quality gates, built artifacts, installed import provenance, and documented scope. | Never reuse baseline totals as new results; no remote release claim without remote evidence. | Completed for recorded 0.9.0 release and separate local M3.1 candidate; consult the separate M3.2 integration record |
| C19 | Runtime/CLI/scaffolds defaulted to Core and source headers could remove requested governance. Separate semantic mode from host posture; require governance by default; retain only explicit trusted-host compatibility opt-out. | Headerless/Core/strict/pure input, `--unsafe-core` conflicts, governed declaration floor, REPL reset, matching scaffold metadata, and Thirst of Gods delegation. `test_security_defaults.py`, `test_governance_entrypoint_defaults.py`. | Implemented; consult security-defaults integration record |
| C20 | Lexical/parser errors could lose failure provenance and formatting could rewrite recovered partial source. Preserve failure through token streams/ASTs and reject malformed programs at execution and formatting boundaries. | Unknown punctuation, invalid escapes, forged/copy-transformed failure markers, imports, explicit compatibility mode, and no write on format refusal. `test_source_failure_provenance.py`. | Implemented; consult security-defaults integration record |
| C21 | A newly exposed stdlib callable could receive no explicit effect classification. Require an exact effect/no-ambient-effect export inventory before guest exposure. | Missing/unknown exports, overlapping classifications, cached exports, no-ambient helpers with effectful callbacks. `test_stdlib_export_classification.py`. | Implemented; host-injected foreign callable provenance remains open |
| C22 | Callbacks and imported closures could retain only one side's restrictions. Carry caller and definer restrictions together through language calls, methods, aliases, callbacks, and cascades. | Multiple policy/authority bindings, revocation during compound authorization, active pure/strict restrictions, and caller/definer lock enforcement. `test_security_defaults.py`. | Implemented; consult security-defaults integration record |
| C23 | Callable parameter covariance and erased callable choices accepted invocations that a selected function could not support. Use contravariant parameters, covariant returns, and retained alternatives checked at every known call. | Nominal-aware exact deduplication, higher-order signatures, mixed arities, argument/result joins, and pipe/pipeline calls. `test_callable_type_conformance.py`. | Implemented in M3.4; consult its separate integration record |
| C24 | Foreach introduced its binding before resolving the iterable, erased known element types, and silently skipped dynamic noniterables. Resolve enclosing scope, retain element/key descriptors, and use native iteration with explicit errors. | Nested nominal records, shadowing, E025 spans, dynamic values, iterator sequencing, per-iteration closure scope, returns, cascades, and denials. `test_iteration_conformance.py`. | Implemented in M3.4; host iterators remain trusted |
| C25 | Constructor values shared instance descriptors, losing callable identity through aliases and selections. Introduce `ConstructorType` and validate every retained function/constructor signature at calls, `new`, and pipes. | Nominal annotations, alias/member resolution, nested collections, E031 noncallables, and callable choices. `test_constructor_type_conformance.py`. | Implemented in 0.9.1; consult its integration record |
| C26 | Cascade returned its awaited value while the checker wrapped it in Task; a dynamic noncallable route evaluated operands twice. Infer the actual operand result and reject invalid calls after one evaluation. | Assignments, returns, callbacks, collections, pipes, worker errors, and governance denials. `test_cascade_type_conformance.py`. | Implemented in 0.9.1; consult its integration record |
| C27 | Governed calls omitted or ambiguously rebound receivers, rejected native data, or admitted mutated/invalid values under an earlier snapshot. Project registered native values, reject duplicate/receiver-conflicting parameters, recheck live values at authorization checkpoints, and bind positive proofs to the submitted original context. | Receiver/result admission, duplicate-binding rejection before defaults/contracts/body, callback mutation, reserved result parameters, bounds, native identity, and no-hook rejection. `test_governed_value_integrity.py`, `test_parameter_binding_conformance.py`. | Implemented in 0.9.1; consult its integration record; wider ownership and handoff contracts remain open |

## Faults revealed while correcting the baseline

| Finding | Disposition and executable repair / validation path |
|---|---|
| Optimized calls could evaluate an effect twice | Fixed in interpreter; assert invocation count and result at optimization levels 0-3. |
| Debug exception reconstruction could turn a governance denial into a catchable ordinary error | Preserve GovernanceViolation and its proof; test debug and release paths. |
| A failed constructor could leave the wrong lexical environment active | Restore environment in finally; test subsequent calls and field initialization errors. |
| Authority was verified only at binding time | Retain signed validity window and immutable claim snapshot; revalidate before effects; issuer revocation/replacement reaches existing bindings. Test exact expiry and broken configured clocks. |
| SQLite archive locks were per Python object, allowing competing chain heads | Reserve the SQLite writer transaction before reading the head; test four independently opened writers. |
| CLI delegation to Thirst of Gods could drop restriction flags | Refuse restricted delegation explicitly; use a converted Tier 1 program for those options. |
| CLI audit/lock could report success after an integrity or write failure | Return failure status and require successful writes; test storage errors and absent/stale locks. |
| An uncaught core-language throw could be printed as a successful return value | Propagate the uncaught failure to CLI exit status; test malformed application data and ordinary handled exceptions. |
| HTTP accepted file URLs and process calls used an implicit shell with error-shaped success strings | Require HTTP(S), explicit response bounds and redirect handling; require subprocess argv and shell=False, with checked status/time/output. Loopback and direct-child tests verify failures. |
| Core closures could retain weaker mode after hardened/required-audit settings changed | Recheck effective mode at each effect, including exported closures; direct embedding receives the same restrictions as CLI. |
| Authority could expire, be revoked, or be replaced during policy/source/audit evaluation | Bind the entry authority and detect in-flight binding changes; revalidate the same credential before releasing a positive decision to an effect. Persist denial when storage is available. This is not an atomic distributed revocation protocol. |
| Formatter emitted invalid mutable/function/enum/struct/error-handler syntax | Align emitted forms with parser grammar and add parse-format-execute round trips; do not keep tests that assert invalid output. |
| Thirst of Gods conversion emitted an invalid placeholder for cascade expressions | Format cascade as source and preserve its complete operand boundary. Reparse and execute the shipped conversion under an explicit stdout policy. |
| Parser recovery could feed partial ASTs to execution/admission/build | Reject failed parses at boundaries; bind original source and parsed spans together. |
| Prior proof methods retained apparently current authority after soundness repairs | Version Shadow engine/method IDs; historical verification is integrity-only and explicitly requested. It cannot recertify the old method. |
| Time/randomness are effects even without file/network I/O | Pure checks cover those callables. General deterministic replay still requires an injected event/clock/randomness model. |
| Accurate Float inference for division exposed operand-order-dependent numeric checks; valid `24 / (6 / 2)` was rejected | Fixed and verified in M3.1: accept mixed Int/Float arithmetic and comparisons symmetrically. Regressions cover nested division and both operand orders. |
| Formatter statement boundaries could merge array, parenthesized, or unary-minus expressions into preceding statements | Fixed and verified in M3.1: preserve statement separation with parse-format-execute regression tests. |
| Scalar Boolean arithmetic and comparison inherited numeric coercion | Fixed in current M3.2 implementation: reject Bool arithmetic, ordering, arithmetic negation, and mixed Bool/present non-Bool equality; allow comparisons with none and retain Boolean equality and logical operators. Native container/key equality remains unchanged. Consult the separate integration record. |
| Nested nominal annotations became Any, same-named declarations could compare structurally equal, and some generic wrappers ignored arguments | Fixed in current M3.2 implementation: recursive lexical resolution, declaration identity, and checks of every wrapper argument/base/arity. Malformed/excess arguments report errors; unknown annotations and omitted argument defaults remain gradual. Consult the separate integration record. |
| Resolving top-level function signatures before nominal declarations erased their parameter/return types | Fixed in current M3.2 implementation: prepare nominal descriptors and recursive struct placeholders before function signatures; preserve runtime declaration order. Resolve signatures before parameter bindings can shadow type names. |
| Known dictionary key annotations were ignored on indexed reads and writes | Fixed in current M3.2 implementation: compare known key types with the declared key annotation. Any keys remain dynamic and runtime hashing/equality is unchanged. Consult the separate integration record. |
| Struct/interface parser errors could repeat without consuming input; standalone cascade calls missed statement checking | Fixed in current M3.2 implementation: ensure parser progress on malformed declaration members and check cascade operands/arguments as statements. Regression tests cover diagnostics and valid execution. |
| A declaration without an initializer lost its annotation in the checker | M3.2 retained the write type. Local definite-assignment analysis now includes none in the read type until a write is established, with runtime enforcement on subsequent writes to those typed bindings. |
| Z3 could equate Boolean true with integer 1 and admit stale assurance | Fixed in current M3.2 implementation: preserve Boolean/numeric result distinctions and reject invalid Boolean operations in modeled paths. Advance Shadow engine to 0.4.0 and convergence methods v4; older engines require explicit historical integrity verification and reanalysis for current assurance. |
| Callable common-type joining could conceal different arities or erase a narrower known alternative through Any compatibility | Fixed in M3.4: flatten known alternatives and deduplicate exact descriptors; require every possible signature at direct and known pipe/pipeline calls. A mixed stage retains known alternatives, checks the callable inputs and includes the fallback result in the join. |
| Runtime call binding used zip, silently dropping excess arguments or leaving missing parameters unbound | Fixed in M3.4: exact positional arity before parameter binding, body/contract evaluation, and fountain defaults. Caller argument expressions retain their existing evaluation order. `test_callable_arity.py` covers the repair; named arguments and trailing data-expression defaults now have explicit binding on both hosts. |
| TypeVariable descriptors with different names could assign or join as the same type | Fixed in M3.4: compare names consistently; different names remain incompatible and join as a value choice. This does not implement quantified generic functions. |
| Pipe fallback typing treated nominal constructors as noncallable, rejecting valid calls and accepting incorrect result annotations | Fixed in M3.4: direct struct/enum constructor names retain nominal return types; struct fields supply argument checks. Explicit instances keep fallback behavior. Ambiguous nominal aliases remain Any until constructor identity has its own descriptor. |

## General Purpose Language

### Execution corrections in M4.1

Deterministic review exposed shared-environment corruption in competing escaped
calls, starvation at five outstanding cascades on a four-worker pool, and caller
shadowing of governed preconditions through inconsistent lexical scoping. These
are priority security/correctness repairs, so M4 execution work starts alongside
the still-open M3 language features.

The interpreter now claims one logical execution across every joined caller and
definer domain, shares file-import ownership and its scheduler, and admits only
same-thread reentry or explicit cascade thread transfer. Nested awaited cascades
execute on the active worker. Governed functions, morphs, and methods retain
their defining environment. Caller restrictions remain conjunctive with definer
restrictions; lexical lookup does not select a weaker authority.

Finite step, cooperative deadline, and call-depth limits apply by default and
combine using the tightest joined host limits, including work already spent.
Cancellation and resource stops latch until the outer run unwinds; guest
handlers and finalizers cannot resume execution after that stop. Idle close
shuts down the import graph's scheduler; borrowed TARL runtimes remain host-owned.
CLI-created resources are released on setup failures and runtime exits.

The CLI review also revealed successful REPL input being replayed. Checked
history is now used for static context only; runtime receives each submission
once. Runtime failure requires `.clear` before continuing because partial state
and effects cannot be reconstructed as a successful static history.

These controls do not implement process isolation, allocation/output quotas,
frontend budgets, total adapter deadlines, or process-tree/stdlib-handle teardown.
Direct host `resolve_import` caching also lacks an explicit lifetime handle;
the next repair path is an owned module-loading API with cache eviction and
escaped-closure tests. Python embedding and its private APIs remain trusted.
M3-M7 and independent acceptance remain open; robotics remains deferred.

The executable API and migration reference is
[GENERAL_PURPOSE_LANGUAGE.md](GENERAL_PURPOSE_LANGUAGE.md).

The language deserves continued engineering only if it becomes useful and its
claims remain inspectable. The near-term product is a readable application
language with explicit effects and reliable ordinary data processing. Rivaling
Python means usefulness, libraries, tooling, portability, diagnostics, and
maintenance over time; syntax count alone cannot achieve that.

### Foundation released in 0.9.0

- Ordinary functions, recursion, closures, loops, exceptions, classes, imports,
  arrays, strings, arithmetic, and strict/pure/governed modes continue to work.
- Nominal enum values and typed mutable struct fields have runtime semantics.
- Dictionary literals and collection helpers support data ingestion and
  aggregation; tuples and bytes expose explicit immutable representations.
- Real file, HTTP, process, SQLite, TCP/UDP, JSON, TOML, cryptographic, and
  collection utilities support small applications. Each API has its own limits;
  network sends do not prove remote application completion.
- A repository example ingests a synthetic JSON dataset, checks values,
  aggregates records, and emits a JSON report. Its end-to-end test is part of
  the suite, rather than a fabricated usage or performance claim.
- The interpreter is the reference execution path. JS supports a checked
  subset. LLVM is a bounded closed-scalar evaluator emitting a verified i32
  result, not a general runtime. Browser execution binds expected source.

The language is not Python-compatible, and these additions do not complete the
remaining milestones below. Unsupported syntax must produce diagnostics until
its semantics, tests, and docs are delivered together.

### Completed local increment: M3.1 sequence semantics

The M3.1 implementation adds one indexing/slicing contract across the
parser, formatter, checker, and reference interpreter. Exact native lists,
strings, tuples, and bytes support sequence reads with non-boolean `Int`
indices, negative offsets, and strict bounds errors. Slices retain container
type, clip bounds, accept omitted/`none` bounds and negative steps, and reject
zero steps. String positions are Unicode code points. List slices copy only
the outer structure. Dictionaries retain native key semantics and indexed
assignment. M3.1 left dictionary key annotation checks for the M3.2 increment
below.

The runtime evaluates a slice receiver and its start/stop/step once in source
order before validation. Indexed assignment evaluates the right-hand side,
receiver, and index in that order. Slice assignment is explicitly unsupported
before any target or right-hand-side effects. Pure/governed callback checks
remain active. Python sequence subclasses and implicit index coercion hooks
are rejected; dictionary key hashing/equality remains an embedding boundary.

Checker changes retain known slice element types, infer numeric division as
`Float`, accept mixed Int/Float arithmetic and comparisons in both operand
orders, and unify `and`/`or` operand types. Imported tuple/bytes values remain
static `Any`. Annotated reservoir checks inspect every source literal element
through a slice, even when its bounds appear to exclude an invalid element;
the checker does not execute bounds.

At M3.1, JS and LLVM rejected slices before artifact emission. Governed Node
now supports list, string, tuple and bytes slices, including shared nested
elements and Unicode code points. Legacy standalone JS and LLVM still reject
slices.
Pyodide uses the interpreter semantics and requires a distribution matching
the current source fingerprint. Shadow
structural/effect traversal includes every slice operand, while symbolic and
sampled semantic analysis abstain. Unknown AST subclasses cannot gain proof
or compiled output by inheriting from an accepted node.

The stored-record audit showed that engine/method identity, rather than AST
replay, determines whether proof evidence is current. This repair therefore
advanced Shadow admission to engine 0.3.0 and v3 convergence methods. Engines
0.1.0/0.2.0 remain readable for explicit historical integrity verification;
their claims require reanalysis. Unary bounds also now retain their actual
source spans instead of inheriting the beginning of the file.

Validation surfaces are `test_sequence_values.py`,
`test_sequence_conformance.py`, and `test_slice_boundaries.py`, covering bounded
sequence corpora, formatter round trips, runtime/checker agreement, operand
effects, and conservative proof/build behavior. The M3.1 verification record
reports 2,255 passed, 1 skipped, and 22 subtests passed with 91.98% statement
coverage. Those results describe its recorded source and artifacts. M3.2 now
supersedes its current proof engine; the historical record remains unchanged.

### Completed local increment: M3.2 Boolean and type coherence

The nominal predeclaration review also exposed callable/type name collisions
that could bypass duplicate checks. Failed function/class declarations now
retain the conflicting nominal binding and report E010 in either source order.

Scalar `Bool` values support `==`/`!=` with other `Bool` values, and retain
ordinary `and`/`or`/`not` behavior. Arithmetic, ordering, arithmetic negation,
and equality between a Bool and a non-Bool now fail instead of treating the
Boolean as a number. This contract applies to scalar operators. Native nested
container equality and dictionary key equality retain their existing behavior,
including the numeric collision between `true` and `1` as keys.

Type resolution now preserves declared enums and structs inside nested generic
arguments. A per-declaration `declaration_id` distinguishes same-named
declarations and avoids recursively comparing a struct's fields to establish
nominal identity. The checker prepares nominal descriptors before top-level
function signatures; runtime declaration order is unchanged. Nested lowercase
primitive aliases and explicitly shadowed nominal names resolve consistently,
including existing runtime struct-field checks.

Every existing generic descriptor checks its constructor, argument count, and
arguments during assignability/unification, including Task, Result, Governed,
and custom GenericType descriptors. Malformed syntax and excess known-wrapper
arguments report errors. Unknown leaf annotations retain static Any fallback,
and omitted type arguments retain compatibility defaults. This is gradual
typing, not a whole-program type-soundness claim.

Known dictionary key types are checked on reads and writes; Any keys remain a
dynamic boundary. The checker tracks assignment on continuing paths. In Core,
a declaration without an initializer begins as `none`. The reference and
governed Node hosts check explicitly typed initializers and later writes,
including captured assignments through `Any`. The checks preserve an existing
binding when an incoming value fails its declared contract.

Connected repairs ensure malformed struct/interface parsing makes progress and
standalone cascade statements check their operands. Shadow's Boolean/numeric
proof repair advances the admission engine to 0.4.0 and convergence methods to
v4. Engines 0.1.0, 0.2.0, and 0.3.0 remain readable only through explicit historical
integrity verification; their claims need reanalysis for current assurance.

Focused regression surfaces include `test_nominal_type_resolution.py` and
`test_type_coherence.py`, plus the scalar, compiler, and Shadow boundary tests.
Consult the current verification record for measured integration results and
limitations. M3's broader language/tooling work stays open, and robotics remains
deferred.

### Completed local increment: M3.3 governance and security defaults

The reference interpreter and CLI now require governance without an enabling
flag. Source `core`, `strict`, and `pure` headers retain their language semantics
without granting ungoverned execution. Pure computation remains usable without
policy; imports, input/output, and mapped sensitive operations require an
allowing decision. Standard-library exports must have an explicit classification.
New projects demonstrate pure calculation under governed metadata. Governed
batch launchers retain the final value internally and require an explicit
stdout operation with policy approval to publish it. The reference REPL keeps
interactive result display.

Compatibility execution is an explicit trusted-host decision through
`Interpreter(allow_ungoverned=True)` or disclosed `--unsafe-core`. CLI security
options cannot be combined with that opt-out. Explicit governed declarations,
active caller/definer policies, pure restrictions, and lock checks retain their
floor. Embedded foreign Python values remain trusted host inputs; their source
identity is not established merely because a lockfile exists.

The initial standalone JavaScript, LLVM and Pyodide builds require an explicit
governance-loss disclosure. The installed Node host adds a policy-bound JavaScript
path for scalar and flat reservoir programs. Its acceptance corpus exercises a
valid alias write, static rejection, dynamic rejection and a denied output.
The next portable collection increment covers nested dictionaries and the
imports, JSON and bounded reads used in the data-report application.

Connected corrections preserve lexical/parser failure provenance, refuse
malformed format inputs before writing, and use UTF-8 for source tooling.
Static proof-obligation reports describe declared semantics and effective
governance without inventing policy/authority requirements for pure computation.
They explicitly limit effect discovery through dynamic dispatch and imported
module bodies. M3 language/tooling, M4 portability/resource containment, and
M5-M7 library/ecosystem/usefulness requirements remain open. This increment
does not claim an OS sandbox, universal proof of safety, or robotics readiness.

### Prior increment: M3.4 callable consistency and iteration

Callable assignment now accepts replacements with contravariant parameters and
covariant returns, retaining exact arity. Known callable common types use an
internal `FunctionUnionType`: one selected function whose possible signatures
are retained, flattened at joins, and deduplicated by exact descriptor equivalence.
Nominal declarations and nested generic/callable arguments remain distinct;
gradual compatibility with `Any` is not evidence of an exact duplicate. Direct
calls and known `|`/`->` calls must satisfy every alternative's arity and parameter
types; their static result joins every alternative's return. No overload dispatch
or source callable-annotation syntax is added. `TypeVariable` name consistency
is repaired without claiming quantified generics.

Pipe review also exposed constructor/instance descriptor ambiguity. Direct
struct constructor names now validate their field signature, and direct enum
constructor names retain nominal results with runtime variant-value validation.
Explicit nominal instances kept the noncallable fallback. At that checkpoint,
ambiguous nominal aliases and Task/cascade operands remained `Any`; runtime
cascade awaited its result while the checker described `Task[T]`. M3.5 addresses
those recorded constructor and cascade gaps below.

The runtime checks required arguments and accepts declared defaults for functions,
lambdas, morphs, governed functions, bound methods and fountain constructors.
Struct construction retains its existing exact field count. The checks precede
callee parameter binding, body execution, contract predicates, and function-policy
evaluation; fountain construction checks before field defaults. Existing caller
argument expressions still evaluate before callable entry. A leading `self`
receiver is excluded from a bound method or initializer's explicit argument
count, and a fountain with no initializer accepts zero arguments.

Foreach checks its iterable in the enclosing scope before introducing the loop
binding. Known lists yield their element descriptor, dictionaries their key
descriptor, and strings `String`; nested nominal identity is retained. Unknown
`Any` stays dynamic. Known noniterables report E025 and dynamic noniterables now
raise `TypeError`. Native iteration evaluates its source once, acquires the
iterator once, and preserves sequencing, per-iteration scope, exceptions,
returns, cascades, and governance denials. Host `__getitem__` sequence objects
now iterate through the native protocol instead of being silently skipped.

The M3.4 verification record covers its original increment. Current behavior
also includes checked lambda returns, direct argument inference, runtime
checks on typed aliases, generators and comprehensions. A known mixed
callable and noncallable choice retains both alternatives. Direct calls,
protected branches and operator-specific results are exercised in
`tests/test_mixed_callable_choices.py`. E030 uses a concise callee label
and preserves the source span. Host iterator methods remain trusted Python
code. Broader resource accounting remains in M4. Robotics remains deferred.

### M3.5 value identity and governed native values

`ConstructorType` separates struct/enum constructor values from their instances.
Aliases, collection selections, and callable alternatives retain that identity;
nominal annotations still describe instances. Known calls, `new`, and pipes use
the same signature checks, including every possible function/constructor
alternative. Struct parameters follow declared fields; enum constructors take
one argument and validate the variant value at runtime. Known noncallable calls
and `new` report E031. Instance pipe fallbacks remain unchanged. A stable
fountain constructor now checks the explicit parameters of its initializer
in declaration scope, including names and defaults. Direct factory reads,
stable aliases and source exports carry their constructor identity into
typed assignments, inputs, returns, yields and fresh collection checks.
Callback checks use the initializer inputs and the runtime callback result
`Any`. See `tests/test_fountain_signatures.py`. Bound methods, mutable
factory aliases and unknown foreign values still require runtime checks.

`cascade expression` is checked as the awaited expression's result, including
known returned callbacks and nested collection types, rather than `Task[T]`.
The dynamic noncallable route raises after evaluating its callee and arguments
once. Thread-pool awaiting, source order, errors, and governance propagation
remain. The current checker treats DNS and HTTPS task handles as opaque
values. It rejects direct calls and member access and preserves both
pipeline fallback types. See `tests/test_opaque_task_operations.py` for
the distinction between `Task[Any]` and an unknown `Any` value.

Governed call entry and exit use independently owned JSON projections of exact
JSON values and registered native structs, fountains, and enums. The
`thirsty.native-value.v1` profile binds runtime scope/declaration tokens and
declared fields or an enum variant. Ordinary JSON parameter paths remain;
native fields use paths such as `row.fields.value`. Explicit `self` and implicit
`this` receivers participate. A governed/contract-bearing parameter named
`result` denies before entry callbacks or the body because exit reserves that
binding; uncontracted parameters and nested fields with that name remain valid.

Review also exposed a duplicate `self` parameter that could substitute an
argument for the receiver in policy context while the body used the actual
`this` object. Duplicate parameters now report E010 across functions, lambdas,
morphs, and methods; runtime binders reject them before parameter binding,
contracts, or bodies, and initializers before field defaults. A remaining
`this` parameter in a method AST reports E901 and fails runtime binding. Source
methods use explicit leading `self` or implicit `this`; explicit leading `this`
is a host-AST convention only because the parser reserves that keyword.
A nonleading `self` remains an ordinary parameter, with the actual receiver
separately included as `this`. Caller argument evaluation remains before entry.

Projection rejects unsupported foreign values, forged native markers, cycles,
invalid layouts, and exceeded depth/node/text/integer budgets without calling
object conversion or traversal hooks. Entry admits one snapshot; live values
must still match it after callback-capable checks and before handoff. Exit
admits a new snapshot after the body and validates the returned value even
without an explicit exit predicate. Positive policy proofs must bind the
original composed context hash captured before evaluation; permitted registered
source enrichment retains its separate evaluated-context checks. Exit contracts
and projection do not add a new TARL exit-policy decision.

The [native context contract](GOVERNED_VALUE_CONTEXT.md) defines the bounded
surface and remaining requirements. Both hosts check dictionary order and
shared collections locally. Checkpoints cannot detect mutations restored
between checks or guarantee atomicity against concurrent host mutation.
Scope tokens alone cannot establish portable source provenance. Arbitrary
host code remains trusted. Global resource
containment, native external handoff validation, composite call receipts,
closure provenance, literal dictionary-key policy semantics, and rollback of
effects preceding exit denial require separate work. M3-M7 remain incomplete;
robotics remains deferred. Final candidate evidence belongs in the separate
[M3.5 record](operations/M3_VALUE_IDENTITY_VERIFICATION.md), not earlier totals.

### Milestones and dependency order

M4 [governed tests](GENERAL_PURPOSE_LANGUAGE.md#governed-tests) provide
all six `thirst::test` helpers on both hosts. See `test_portable_testing.py`
for guarded callbacks, assertion privacy, test report authorization, byte
limits and failure before and after dispatch.

M4 [governed logging](GENERAL_PURPOSE_LANGUAGE.md#governed-logging)
supports all four log levels on the reference and governed Node hosts.
Message-specific policy checks, private diagnostics, shared byte limits
and audited publication are covered in `test_governed_logging.py`.

M4 [private output diagnostics](GENERAL_PURPOSE_LANGUAGE.md#private-output-diagnostics)
keep denied log and test messages out of reference errors while preserving
exact-message authorization and the original proof. See
`test_native_output_privacy.py` for all six writers and the audit checks.

M4 [ordered set results](GENERAL_PURPOSE_LANGUAGE.md#ordered-set-costs)
spend the shared sequence allowance on both hosts. See
`test_ordered_set_result_budget.py` for aliases, distinct members,
comprehension projection order, imports and terminal stops.

M4 [binary integer fields](GENERAL_PURPOSE_LANGUAGE.md#binary-integer-fields)
reserve encoded bytes on both hosts after validation. See
`test_binary_result_budget.py` for exact allowances, failure order,
shared spending across codecs and atomic publication.

M4 [TSCG-B text frames](GENERAL_PURPOSE_LANGUAGE.md#portable-tscg-b-text-frames)
share the sequence and step budgets across both hosts. The standalone codec
retains its wire format and signatures. See `test_tscgb_result_budget.py`
for input and checksum steps, verified text, exact limits and publication.

M4 [JSON result costs](GENERAL_PURPOSE_LANGUAGE.md#json-result-costs)
cover ordinary and schema-checked decoding, plus exact ASCII serialization
on both hosts. The private broker enforces the remaining allowance.
See `test_json_result_budget.py` for nested data, schema failure, exact
limits and atomic publication after a successful policy decision.

M4 and M5 share the [portable YAML subset](GENERAL_PURPOSE_LANGUAGE.md#portable-yaml-subset)
across both hosts. The broker enforces YAML import permission and the
remaining result allowance. See `test_portable_yaml.py` for Unicode byte
and sequence limits, invalid inputs and atomic replacement under policy.

M4 and M5 share [TOML configuration](GENERAL_PURPOSE_LANGUAGE.md#portable-toml-configuration)
on the reference and governed Node hosts. The private broker checks import
authority and the remaining result allowance. See `test_portable_toml.py`
for calendar values, nested tables, numeric fidelity, malformed input,
budget stops and permission-gated atomic replacement.

M4 [CSV result costs](GENERAL_PURPOSE_LANGUAGE.md#csv-result-costs)
cover decoded tables and serialized records on both hosts. The broker
checks the remaining allowance before sending the result to Node.
See `test_csv_result_budget.py` for exact limits, recoverable input
errors and the distinction between a budget stop and denied publication.

M4 [Unicode result costs](GENERAL_PURPOSE_LANGUAGE.md#unicode-result-costs)
extend the run-wide sequence allowance to trimming, normalization, locale
casing, grapheme splitting and grapheme slicing. Both hosts account for UTF-16 expansion
and contraction. The private broker checks a bounded reply allowance and
Node charges the actual returned units. See `test_unicode_result_budget.py`.

M3 and M4 share [Unicode scalar escapes](GENERAL_PURPOSE_LANGUAGE.md#writing-unicode-scalar-values)
through the source lexer. The formatter, editor diagnostics and both hosts
preserve exact decoded values, including governed effect targets. UTF 101
uses portable source spelling for examples outside the PDF code font.
This covers scalar literals. Grapheme operations remain explicit library
calls and strings retain their original normalization.

The [permission report](GENERAL_PURPOSE_LANGUAGE.md#permission-report) covers
M5 and M7 with schema-checked input, ordered set comparison, dictionary
updates and a policy restricted to two imports and console I/O. The reference
and governed Node hosts expose the same 26 collection functions. Both support
structural set membership for bytes, tuples and nested ordered sets with
bounded traversal. Dictionary literals, comprehensions, updates and grouping
now support the same portable immutable keys. Plain and payload enum
values retain identity in dictionaries, tuples, sets and duplicate removal.
Both hosts enforce key and value annotations through aliases. JSON and
governed call projections continue to require string keys. `Set[T]`
annotations carry member types into iteration, comprehensions, callable
signatures and dictionary keys on both hosts. `thirst::collections.has`
checks dictionary keys and ordered set members. Both hosts preserve the
first numeric representative through set construction and algebra.
[Ordered set comprehensions](GENERAL_PURPOSE_LANGUAGE.md#ordered-set-comprehensions)
extend M3 and M4 with scoped projections, checked member types and per-row
limits before duplicate removal.
The [shared projection budget](EXECUTION_CONTROL.md#total-selected-rows-in-one-run)
charges selected rows before guest code runs in a projection. Both ordinary
hosts enforce one total across nested expressions and imported functions.
M4 also covers cumulative native sequence result limits on both ordinary
hosts. [Range access](GENERAL_PURPOSE_LANGUAGE.md#range-indexing-and-lazy-slices)
adds exact cardinality, scalar reads and lazy slices without materializing
the interval. [Membership](GENERAL_PURPOSE_LANGUAGE.md#membership-with-contains)
now supports both hosts, including bounded searches and early producer
disposal. [Builtin reads and removals](GENERAL_PURPOSE_LANGUAGE.md#reading-and-removing-items)
use checked indices and typed reservoirs on both hosts. String indexing
and length have a shared work charge and avoid a temporary array of
characters. [Text splitting](GENERAL_PURPOSE_LANGUAGE.md#splitting-text-into-fields),
joining and replacement now share the run's sequence allowance on both
ordinary hosts. General allocation accounting remains open.

| Milestone | Work and prerequisites | Exit evidence |
|---|---|---|
| M1: trustworthy existing behavior | C01-C15, C17, C19-C27, authority lifetime, all newly revealed regressions | Full test suite with optional analysis/docs enabled, coverage floor, Ruff/Black/mypy, no unexplained failures, artifact verification |
| M2: usable data/application foundation | M1; collections, dictionary literals, enums/structs, binary/text conversion, real bounded network, practical application example | End-to-end .thirsty programs, malformed data controls, capability denial before effect, cleanup on failures |
| M3: language semantics and tooling | M2; separate M3.1-M3.4 integration records and M3.5 value-identity implementation; remaining numeric domains, broader Unicode/text tooling, default/named args, optional/result values, guest iterators/generators, additional comprehension forms, protocols/generics, and broader diagnostics | Executable language conformance corpus; formatter/parser round trips; error-span tests; supported-feature matrix |
| M4: one complete portable execution target | M3; governed Node lowers runtime contracts, declared effect bounds, and typed instructions for console I/O, imports, calls, constructors, pipelines, branches, enum matches, loops, returns, yields, throws, recovery, variable and symbol declarations, writes, unary and binary operators, eager combinations, guarded expressions, type tests, member access, indexing, slicing, comprehension clauses and projections, reservoir and dictionary literals, Result and quenched construction, and the `flood`, `drip`, `evaporate` and `condense` expressions from checked module facts. Named fountain annotations enforce declaration identity on both hosts. Broader instruction-level typed/effect-aware IR, resource accounting, cancellation, scheduler ownership and deterministic teardown remain open. Ordinary governed Node runs have host-selected step, call-depth and elapsed-time limits. | Interpreter/backend differential corpus; fuzzing and adversarial resource tests; documented architecture/OS matrix |
| M5: practical standard library and interoperability | M3-M4; paths and atomic I/O, decimal/statistics/date/time, async streams, TLS/DNS, serialization schemas, constrained Python/FFI adapter | Real integration fixtures; permission and error tests; defined ownership/encoding/cancellation across every foreign boundary |
| M6: distribution and ecosystem | M4-M5; package identity, artifact signatures, resolver constraints, transitive lock graph, isolated dependency builds, language server and documentation tooling | Reproducible clean installation, offline locked operation, malicious package tests, upgrade/rollback compatibility corpus |
| M7: sustained usefulness | M2 onward; CLI automation, report processing, small local services, database programs and package consumers | Maintained applications; published reproducible benchmarks with workload/hardware/version data; compatibility policy |
| M8: ecological robotics and swarms | Deferred by user; start only after priority fixes and general-purpose implementation | A separate approved requirements/assurance plan before physical-world features |

[The Thirsty source language server](THIRSTY_LANG_UTF_101.md#thirsty-source-language-server)
adds compiler diagnostics and document outlines to M6. It uses the installed
CLI and checks editor buffers without opening their import targets.

M3 now includes [runtime fountain type tests](GENERAL_PURPOSE_LANGUAGE.md#runtime-type-tests)
on the reference and governed Node hosts. They use the same nominal declaration
identity as fountain annotations and refine immutable bindings on proven branches.

M3 also includes explicit [interface implementations](GENERAL_PURPOSE_LANGUAGE.md#interface-contracts)
on the reference and governed Node hosts. Calls check arguments and results
and retain caller, construction, and defining effect restrictions. The C10
rejection describes the earlier parser-only interface form.

M3 includes exact positional tuple annotations on the reference and governed
Node hosts. Tuple length and member contracts are enforced through dynamic
bindings and nested writable collections. Known indices retain their slot's
type, and statically known tuple operations retain positions within the
annotation bound.

There is no invented completion date or performance claim. Each milestone is
split into independently reviewable increments. New failures become entries in
this register before their milestone can close.

[Pipes and pipelines](GENERAL_PURPOSE_LANGUAGE.md#pipes-and-pipelines) run on
both hosts through the ordinary checked call path. The formatter preserves
mixed precedence and grouped right-hand stages.

[Combine operators](GENERAL_PURPOSE_LANGUAGE.md#combine-operators) share eager
Boolean, dictionary merge, and reservoir concatenation semantics on both hosts.
Each visited collection item consumes an execution step.

[Guarded expressions](GENERAL_PURPOSE_LANGUAGE.md#guarded-expressions) share
short-circuit behavior and branch-aware checking on both hosts. The formatter
preserves the boundary between the condition and enclosing operators.

[Awaited cascades](GENERAL_PURPOSE_LANGUAGE.md#awaited-cascades) yield the
completed value on both hosts. Governed Node uses the ordinary checked call
path and shares the run's finite execution limits.

[Named arguments](GENERAL_PURPOSE_LANGUAGE.md#named-arguments) bind values by
declared names while preserving source-order evaluation on both hosts.
Known callable descriptors carry names and both hosts verify dynamic binding
before running the body. [Parameter defaults](GENERAL_PURPOSE_LANGUAGE.md#parameter-defaults)
fill omitted trailing slots on both hosts after validating the call shape.
Read-only data expressions can use earlier values and the declaration
environment. The assembled typed arguments participate in normal contract
and governance checks.

[Nested named functions](GENERAL_PURPOSE_LANGUAGE.md#nested-named-functions)
are portable across the reference and governed Node hosts, including live
captures, recursion, and call-time restrictions on escaped functions.
[Named transforms](GENERAL_PURPOSE_LANGUAGE.md#named-transforms-with-morph)
use the checked call path on both hosts, including exported morphs, nested
captures, typed arguments, and inherited effect restrictions.
[Anonymous functions](GENERAL_PURPOSE_LANGUAGE.md#anonymous-functions)
share the portable calling path and check their declared scalar and
collection types on entry and return. The checker infers unannotated lambda
results from reachable explicit returns and implicit completion, including
branch, recovery, and cleanup outcomes. A direct call to a lambda expression
also infers parameters from its checked positional and named arguments and
omitted defaults. This applies to direct pipeline stages and cascaded calls.

[Optional values](GENERAL_PURPOSE_LANGUAGE.md#optional-values) are portable
through Quenched[T] and condense. Reference and governed Node enforce the same
payload and shape contracts at annotation boundaries and through aliases.
Reads can produce the payload or none. [Recoverable results](GENERAL_PURPOSE_LANGUAGE.md#recoverable-results)
carry an immutable success or failure variant on both hosts. Typed bindings
validate the active payload and keep constraints on mutable aliases. Reference
governed function proofs include the result projection. The shared checker
[refines branch types](GENERAL_PURPOSE_LANGUAGE.md#type-narrowing-in-branches)
for immutable optional and Result values, including short-circuit conditions
and facts shared by every path that reaches the next statement.
[Runtime type tests](GENERAL_PURPOSE_LANGUAGE.md#runtime-type-tests) let both
hosts check portable scalar and nominal identities before using dynamic input.
The same branch rules refine an immutable value after a proven test.
[Definite assignment](GENERAL_PURPOSE_LANGUAGE.md#definite-assignment)
uses the same continuation paths to prove an actual write. Core keeps
observable none at declaration, and both hosts check writes to delayed typed
bindings at runtime.

[Absolute value and ordered selection](GENERAL_PURPOSE_LANGUAGE.md#absolute-value-and-ordered-selection)
run on the reference and governed Node hosts. Direct calls check arity and
operand kinds. Selection keeps the first tied argument without converting
it. Integer magnitude checks also apply to indirect calls to `abs`.
See `tests/test_portable_extrema.py`.

[Collection conversions](GENERAL_PURPOSE_LANGUAGE.md#converting-text-and-binary-data)
share the total allowance across tuples, lists, Bytes and strict UTF-8
on both hosts. Both account for the same traversal steps and distinguish
UTF-8 byte counts from UTF-16 output sizes. See
`tests/test_collection_conversion_budget.py`.

[Dictionary snapshots](GENERAL_PURPOSE_LANGUAGE.md#dictionary-snapshots)
reserve their complete result before copying. The dictionary constructor
charges each visited pair on both hosts. See
`tests/test_dictionary_projection_budget.py`.

[Combining collections](GENERAL_PURPOSE_LANGUAGE.md#combining-collections)
charges both hosts for zip rows and cells, flattened leaves and first
occurrences retained by `unique`. The operations share one cumulative
allowance. See `tests/test_collection_combination_budget.py`.

[Collection sums](GENERAL_PURPOSE_LANGUAGE.md#collection-sums) check every
integer operand and running total on both ordinary hosts. Each visited item
spends a step. See `tests/test_collection_sum_limits.py`.

[Scalar string comparisons](GENERAL_PURPOSE_LANGUAGE.md#comparing-strings)
and string selection now meter the examined prefix on both ordinary hosts.
The ordinary JavaScript compiler no longer creates arrays for both inputs.
The shield v1 emitter retains its original bytes for signed artifacts.
See `tests/test_text_comparisons.py`.

[Nested sequence comparisons](GENERAL_PURPOSE_LANGUAGE.md#comparing-nested-sequences)
charge for visited pairs and nested text in lists, tuples and bytes.
The reference and governed Node hosts bound descent and retain existing
element equality, prefix order and first-tie selection.
See `tests/test_nested_comparisons.py`.

[Membership candidate comparisons](GENERAL_PURPOSE_LANGUAGE.md#comparing-membership-candidates)
use the same text and sequence budgets during list, tuple and producer
search. Both hosts stop on exhaustion even inside generator cleanup and
guest recovery. See `tests/test_membership_comparison_cost.py`.

[Stable sorting](GENERAL_PURPOSE_LANGUAGE.md#stable-sorting) reserves the
result before any key effects. Both ordinary hosts use the same merge
order and charge nested and text comparisons. See
`tests/test_portable_sort_budget.py`.

[Collection transforms](GENERAL_PURPOSE_LANGUAGE.md#collection-transforms)
bound callback input on both ordinary hosts. Tests cover appends and
replacement during traversal, fixed and incremental result accounting,
early stops and policy denial in `tests/test_collection_transform_budget.py`.

The portable
[literal text tools](GENERAL_PURPOSE_LANGUAGE.md#literal-unicode-text-tools)
cover split, join, replace, trim, scalar indexing, and exact prefix and suffix
checks. Both hosts validate well-formed strings and bound UTF-8 sizes and
piece counts. The namespace import is governed while the operations can run
inside an empty function effect bound. The same namespace now offers explicit,
bounded NFC, NFD, NFKC, and NFKD normalization through the Python supervisor's
Unicode database on both hosts. The separate
[grapheme namespace](GENERAL_PURPOSE_LANGUAGE.md#unicode-grapheme-clusters)
splits, counts and slices Unicode 17.0 extended grapheme clusters on both
hosts with bounded scans, import authorization and the full Unicode
conformance corpus. The [casing namespace](GENERAL_PURPOSE_LANGUAGE.md#locale-aware-unicode-casing)
now applies bounded Unicode 17 lower and upper casing on both hosts, with
explicit default, Turkish, Azerbaijani, and Lithuanian profiles.

The local governed Node target supports nested dictionaries with immutable keys and
recursive collection contracts. The portable collection corpus exercises valid
mutation, static rejection and runtime rejection through an `Any` alias. The
portable control-flow fixtures exercise conditional validation, scoped mutation,
bounded iteration and uncaught errors. The recovery fixtures check typed
thrown values, cleanup after ordinary failures, and propagation of policy
denials and execution stops across both handlers and finalizers. The flow
fixtures also verify stdout denial inside a branch. The installed verifier runs the unchanged data-report entry point on
both hosts with governed file and environment reads. It covers the default
input, an alternative input with a separate read grant, and denial of file
access and stdout. The Node reader uses held handles and refuses symlinks and
reparse points inside the host-selected working directory. Portable slice
checks compare both hosts for signed strides, Unicode, shallow aliases and
policy denial during a bound. The binary-record fixture exercises immutable
tuples, byte ranges, strict UTF-8 conversions, tuple serialization and a
denied collections import. The Node runtime charges sequence copying and
encoding to the same step budget as the surrounding code. The nominal
record fixtures use module-scope structs, enums and constructor aliases
with the same checked fields on both hosts. They exercise writes through
`Any`, declaration identity in shared collections, and stdout denial.


[Positioned binary file reads](GENERAL_PURPOSE_LANGUAGE.md#positioned-binary-file-reads)
let an application process a large regular file in bounded windows. Both
hosts reauthorize the selected path for each read and charge for returned
bytes. This extends M5 I/O to chunked processing of regular files.

The governed Node compiler supports module-scope local source imports on
Windows and Linux. It verifies the complete source closure at launch and
checks each local import before initializing the module. The closure tests
cover independent import state and nominal identities, caller and definer
restrictions, transitive import denial, and dependency modification after
build. Dynamic source imports, package and dependency management, and
separate policy bindings for individual Node modules remain open.
The `thirsty check` command analyzes the portable local graph in dependency
order and tracks exported signatures and per-import nominal identities.
[The module check example](GENERAL_PURPOSE_LANGUAGE.md#type-check-a-local-module-graph)
shows caller diagnostics and locked checking. Governed Node builds and
artifact verification apply the same check and use per-import nominal
identities when emitting annotations.

The reference and Node launchers accept the same V2 project lock. Node
builds can bind the lock into the verified artifact. Locked launches
refuse missing or changed source inputs and a different lock before
execution, while each effect still requires TARL authorization.
[Signed governed Node artifacts](GENERAL_PURPOSE_LANGUAGE.md#signed-governed-node-artifacts)
add detached Ed25519 authentication using a release key chosen outside the
artifact. The launch checks the signature over the bytes it passes to Node.
An [operator-approved release channel](GENERAL_PURPOSE_LANGUAGE.md#operator-approved-node-release-channels)
now records the active signed digest, rejects superseded artifacts on
new launches, and records explicit restoration as a new generation.
Operators can suspend future admissions without the artifact or signing
key and resume explicitly with a reviewed signed build.
Remote resolution, release-store key rotation, protected backup recovery,
and a pinned Node toolchain remain open.

The reference and Node hosts publish bounded UTF-8 output through
`thirst::fs.write_file_atomic`. Policy authorizes the exact output target.
Tests cover preserving an existing file on denial, cancellation and failed
staging, and concurrent creation without overwriting a successful publisher.
Both hosts also support guarded directory creation. Each missing ancestor
requires its own write grant before the first creation. Node uses
launch-relative targets and checks any declared function effect bound.

Guarded single-entry cleanup also works on both hosts through
`thirst::fs.remove`. Node uses a separate launch-relative `write` target.
Both hosts protect the active operator audit archive and its SQLite
companions. The CLI and broker tests cover exact authority, terminal
denial, qualified directory names and nonrecursive removal.

Both hosts now enforce `requires`, `ensures` and `invariant` for named
functions. The Node compiler retains argument bindings, result checks,
and effect bounds. The Node broker evaluates the exact projected entry
context under the static TARL policy and can persist its launch-bound proof.
The installed conformance suite checks proof parity, terminal denials,
snapshot mutation, local imports, and large integer values in native policy paths.

Reference and Node can share an explicit TARL context schema. Node verifies
the canonical schema against the artifact before starting guest execution.
`VALUE_OR` supports mixed call and effect policies by giving an absent
field a typed fallback while retaining fail-closed validation of malformed
and wrong-type context.

Both hosts support bounded exact `Decimal` values with explicit rounding.
The parity fixture calculates a report in a pure imported module, uses the
same V2 project lock on both hosts, and publishes the result through a
separately authorized file target.

Both hosts support proleptic Gregorian dates and exact Unix-microsecond
conversion for explicit UTC and fixed-offset timestamps. Pure calendar
calculations require import permission. Live clock adapters use distinct
TARL read targets for UTC text and epoch milliseconds. [Named IANA zones](GENERAL_PURPOSE_LANGUAGE.md#named-iana-time-zones) now use an offline 2026f
snapshot on both hosts with explicit repeated-time selection and rejection
of skipped times. Deterministic replay of live inputs remains open.

[Lazy integer ranges](GENERAL_PURPOSE_LANGUAGE.md#lazy-integer-ranges) add
a replayable iterator source for loops and both comprehension forms on the
reference and governed Node hosts. The bounds are typed and immutable, the
import is governed, and all advances share the execution budget.

[Lazy producers](GENERAL_PURPOSE_LANGUAGE.md#lazy-producers-with-thirstiter)
let a guest supply a step function and state to loops and comprehensions on
both hosts. Creation and early exit do not prefetch. Each pull preserves
creator, definer, and consumer restrictions, including `sip` admission and
the execution budget. `Unfold[T]` checks yielded items before delivery
and provides the item type to loops and comprehensions. The contract follows
aliases without prefetching or weakening pre-existing mutable constraints.
Named and anonymous [generator functions](GENERAL_PURPOSE_LANGUAGE.md#suspended-generator-functions)
supply suspended bodies with `glass*` and `yield` on both hosts. They
reuse `Unfold[T]` delivery checks and run each resumption under the active
limits and effect restrictions. Both hosts close entered generator cleanup
frames on ordinary traversal exit. A terminal denial or stop prevents the
remaining guest finalizers from running. The reference and governed Node hosts
support fountains, including generator methods, mutable typed fields, named
constructor arguments, detached receivers, and TARL checks over receiver fields.
The [fountain iteration protocol](GENERAL_PURPOSE_LANGUAGE.md#iterating-over-a-fountain)
lets a guest-defined fountain supply an `Unfold` to loops and comprehensions on
both hosts. The factory and receiver restrictions cover the entire traversal,
including a producer created outside the fountain.

[Structured loop transfers](GENERAL_PURPOSE_LANGUAGE.md#leaving-or-skipping-a-loop)
give for and refill loops local break and continue on both hosts. Three-clause
refill updates run after cleanup on continue. The transfer cannot be caught as an
ordinary error, and a denied effect or exhausted budget prevents the update.

[Counted repetition](GENERAL_PURPOSE_LANGUAGE.md#repeating-a-block-with-times)
runs the existing times statement through governed Node. A single evaluation
determines the count. Both hosts meter iteration and preserve effect denials,
cleanup, and transfers. Portable count conversion includes Unicode decimal
text without adding a broker operation.

[Governed standard input](GENERAL_PURPOSE_LANGUAGE.md#reading-standard-input-with-sip)
lets the reference and Node launchers read bounded UTF-8 lines from redirected
stdin. Each line requires an independent TARL admission. Both launchers leave
unadmitted pipe bytes unread, including after an earlier allowed line.
Both launchers can interrupt a blocked pipe read at the run deadline, even
when another reader took the available input. The reference launcher bounds
each admitted reader by the remaining step allowance and reaps it when the
run stops. Both launchers can enforce a
[cumulative stdin byte allowance](EXECUTION_CONTROL.md#cumulative-stdin-budget)
across imported calls, without consuming any byte beyond that allowance.

The reference and governed Node hosts can validate incoming JSON against an
explicit structural schema before returning the decoded data. The same validator
checks required and additional fields, nested values, array items, and bounds.
The existing JSON namespace import governs both hosts' access to the operation.

Exact Decimal totals, arithmetic means and medians now run on both hosts.
The functions accept bounded reservoirs or tuples, preserve Decimal precision,
round only where requested, and charge sample processing and sorting to the
active run.

[Exact decimal variance and standard deviation](GENERAL_PURPOSE_LANGUAGE.md#exact-decimal-variance-and-standard-deviation)
add population and sample measurements through `thirst::statistics`. Both
hosts charge the work to the active run and admit the module through ordinary
import policy, including inside a locked source dependency.

The governed Node host now exposes the reference pathname library. Lexical
operations share the host's pathname rules, while working-directory reads
keep the same argument-specific authority and function effect bounds.
The build manifest lists those read targets separately from filesystem access.

## Distinctive security features worth pursuing

These are language-specific proposals unless explicitly marked implemented.
They need concrete syntax/semantics and tests before being advertised as features.

The first [stdout shield milestone](DEFENSIVE_COMPARTMENTS.md#running-the-first-milestone)
ships in 0.9.1 on the reference and Node hosts. Local development adds a durable
stdout grant ledger shared by both hosts across restarts and independent
operator stop for new stdout dispatches. Trusted operators can replace a generation.
Both hosts refuse retired-generation grants at dispatch. Trusted operators
can require durable audit per managed run. An archive failure denies a new
stdout dispatch and leaves independent stop available through the shield ledger.
The embedding shield supervisor can also release a bounded, opaque input
through a named recipient adapter after checking the signed scope and the TARL
release policy. Both hosts also send fixed, signed incident selectors to a
bounded review inbox through the same durable admission boundary. An
operator reviews reports and decides whether to intervene. A managed shield
can capture one bounded, digest-verified UTF-8 file using held-path reads and
obtain separate authority to deliver it to the data-report consumer. The
[offline disclosure review](DEFENSIVE_COMPARTMENTS.md#review-widening-of-a-disclosure-policy)
replays concrete TARL decision changes against exact sources and schemas.
The [disposable promotion store](DEFENSIVE_COMPARTMENTS.md#qualify-promotion-in-a-disposable-source-store)
qualifies independent review of exact source changes and atomic promotion
under live authority. OS worker isolation remains open.

1. **Effect types and capability attenuation.** Local development implements
   [exact function effect bounds](GENERAL_PURPOSE_LANGUAGE.md#function-effect-bounds)
   on the reference and governed Node hosts. A caller and its callees, including
   callbacks and module exports, operate within the intersection of their bounds.
   The checker catches directly visible violations, and the hosts enforce the
   same limit at dispatch. General effect inference, effect parameters for
   higher-order signatures, and delegation of time and budget limits remain open.
2. **Authority lifetime as a value property.** Current effects revalidate signed
   identity windows and live issuer trust. Extend this to single-use or affine
   capability handles with explicit transfer/revocation and request-bound receipts.
   A decision proof must never be mistaken for authority to repeat an effect.
3. **Reproducible governed execution.** Existing proof fields bind policy,
   context, schema, time, and normalization. Extend receipts to code/runtime/lock
   identities and adapter inputs/results, with redacted commitments for secrets.
   Define trusted input boundaries; signatures do not prove truthful sensors or
   external service responses.
   Audited ordinary runs on both hosts record launch identity, entry source,
   Python runtime and checked lock fingerprints in their TARL proofs. Node
   also records the verified JavaScript artifact digest. Operators can require
   persistence before broker dispatch. On both hosts, audited local source
   imports carry the checked dependency digest and resolved target digest in
   the pre-execution decision. Ordinary stdout has a proof-linked intent
   and a host observation on both runtimes. Atomic UTF-8 file publication
   records the selected destination digest and its link, rename, or
   replace result on both runtimes. Missing terminal records stay
   unresolved across restarts. Foreign dependencies, other adapters,
   downstream receipt, and complete runtime capture remain open.
4. **Resource effects and bounded evaluation.** Shadow sampling now has real AST
   budgets. Extend CPU/memory/output/network/time budgets to the runtime, ensure
   cancellation reaches blocking adapters, and use OS isolation for hostile code.
   Native repetition and concatenation now share a pre-allocation sequence
   result limit on both hosts. AST estimates and host threads are not a
   process sandbox.
5. **Typed data provenance and units.** Add validated data types, units, schema
   versions, and explicit conversions useful in ordinary applications. Reject
   implicit narrowing, ambiguous encodings, and invalid numeric values at trust
   boundaries. No physical-device implementation is part of this increment.
6. **Proof-aware mutation admission.** Current Shadow records distinguish PROVEN,
   OBSERVED, UNKNOWN, VIOLATED, and INAPPLICABLE and never authorize execution.
   Extend evidence only for specified semantics; unsupported programs abstain.
   Method upgrades invalidate stale claims without erasing historical records.
7. **Auditable foreign interfaces.** Add a narrow explicit Python bridge only
   after effects, schemas, ownership, cancellation, and process isolation are
   specified. Returning arbitrary Python objects or unrestricted getattr would
   break the intended boundary and is not an acceptable shortcut to Python's
   library ecosystem.

The [portable CSV library](GENERAL_PURPOSE_LANGUAGE.md#portable-csv-records)
adds bounded tabular text input and deterministic output on the reference and
Node hosts. Both use the same codec and require an admitted library import.
The installed report exercises distinct grants for input, atomic output and
stdout, including denied publication. Headers and any domain types stay under
the caller's control.

## Remaining issues and repair paths

[Runtime error locations](GENERAL_PURPOSE_LANGUAGE.md#guest-source-locations-for-runtime-errors)
report the failing guest line and column on both ordinary hosts, including
calls into local dependencies. This covers fault localization in M3.
The [reference source debugger](GENERAL_PURPOSE_LANGUAGE.md#reference-source-debugger)
can set breakpoints in the entry module or local dependencies, step between
guest statements, and cancel a paused run. The [governed Node debugger](GENERAL_PURPOSE_LANGUAGE.md#governed-node-source-debugger)
uses the same commands at the compiler's guest statement locations.

| Issue | Classification | Next concrete work |
|---|---|---|
| Positional access to standard module dictionaries selected different functions across hosts | Fixed in local development | Governed Node keeps reference order for supported exports across 33 shared modules. See `test_stdlib_order.py` and the [host inventory](THIRSTY_LANG_UTF_101.md#81-imports). The reference host retains three additional modules and eight additional members. |
| Identical floating-point records consumed different byte budgets on the two ordinary hosts | Fixed in local development | Both hosts use the same fixed and scientific notation boundaries. The 75-byte example in `test_stdout_display.py` now fits on both. |
| Ordinary output could expand a shared value before checking its byte budget and reveal host implementation details | Fixed for guest stdout in local development | Both hosts traverse nested output incrementally and use portable struct and callable displays. See `test_stdout_display.py`. Rebuild and re-sign ordinary governed JS artifacts when upgrading. |
| Repeated ordinary Node output started a process for each check and write, exhausting the execution deadline | Fixed in local development | The verified launcher reuses one stdout process per launch for bounded requests. Each request enters the policy broker independently. The private data and shield paths remain separate. See `test_js_broker_transport.py` and `test_stdout_receipts.py`. |
| Authorized guest stdout could accumulate across a run without an output cap | Fixed in local development | Both ordinary hosts have a host-selected canonical UTF-8 stdout budget. Oversize records stop execution before publication. Reference calls and cascades share the budget. See `test_stdout_budget.py`. |
| Oversized source and deeply nested syntax could reach decoding or recursive analysis without a common limit | Fixed in local development | Source reads, tokens, grammar nesting, AST size and pass diagnostics are bounded before either host runs code. See [frontend source limits](EXECUTION_CONTROL.md#frontend-source-limits) and `test_frontend_limits.py`. |
| Reference imports lacked shared source limits and Node checked total dependency bytes after initial analysis | Fixed in local development | Both import paths cap attempts, nesting, and total source bytes, including repeated cached expansion. See [local source import budget](EXECUTION_CONTROL.md#local-source-import-budget) and `test_source_import_budget.py`. |
| Database reporting depended on reference-only connection handles | Fixed for detached SQLite snapshots in local development | Both hosts query immutable database bytes with bounded read-only SQL, exact portable values, and separate file-read authorization. See [portable SQLite snapshot queries](GENERAL_PURPOSE_LANGUAGE.md#portable-sqlite-snapshot-queries) and `test_portable_sqlite_snapshot.py`. |
| Hashing and signatures accepted only text on the reference host | Fixed in local development | Both hosts hash, authenticate, sign, and verify bounded raw bytes or UTF-8 text. OS entropy requires dedicated per-operation TARL reads. See [portable crypto and entropy](GENERAL_PURPOSE_LANGUAGE.md#portable-crypto-and-entropy) and `test_portable_crypto.py`. |
| Immutable byte values could not be declared in function and data contracts | Fixed in local development | `Bytes` supports typed bindings, parameters, returns, struct fields, and nested collection contracts on both hosts. Indexing and iteration infer `Int`. Tests exercise runtime rejection of wrong values flowing through `Any`. |
| Governed call snapshots denied immutable tuples | Fixed in local development | Both hosts project ordered members under a distinct native marker. Context budgets, live rechecks, and archived entry proof hashes include the tuple envelope. See `test_governed_tuple_values.py`. |
| Governed call snapshots denied immutable binary values | Fixed in local development | Both hosts project the exact byte length and SHA-256 under the reserved native marker. TARL admission and archived decision proofs bind that projection. Bound binary work, deny forged shape and added dotted fields, and detect equal-length substitutions at live checks. |
| Operators could not verify original binary arguments directly against a retained call proof | Fixed for JSON, tuples and file-backed Bytes in local development | Reconstruct file-backed Bytes arguments at JSON Pointer paths, including inside declared tuples. Select the governed ALLOW under the expected run and verify the exact context and policy against an independent archive checkpoint. |
| A checkpoint shared during handoff required separate authentication | Fixed in local development | Sign the checked proof archive head, record count, and archive identifier with a dedicated Ed25519 key and verify against an independently trusted public key. |
| Guarded reference reads opened a separate path after policy authorization | Fixed in local development | `thirsty run --path-guard-root DIR` and embedded guards bind `thirst::fs.read_file` to one canonical name across governing frames. Linux and Windows open the regular file through held handles. See `test_confined_file_read.py`. |
| Guarded reference atomic writes could authorize a different path than they published | Fixed in local development | Both authority checks use the absolute path selected before staging. `test_file_output.py` covers an intervening working-directory change and terminal denial after staging. |
| Guarded reference source imports could reopen a resolved name after policy approval | Fixed in local development | The importer uses a held regular-file open and checks one captured byte sequence against every active lock. See `test_guarded_source_import.py` for transitive imports, exact-path policy, and changed or conflicting source digests. |
| Reference metadata operations resolved the original path after authorization | Fixed in local development | Guarded `exists` and `list_dir` query the canonical name selected across guarding frames. `test_guarded_file_metadata.py` covers denied roots, missing paths, links, and working-directory changes. |
| Governed Node lacked file metadata operations | Fixed in local development | Both hosts support `exists` and `list_dir`. Node authorizes exact read targets and returns a Boolean or a bounded list of strings over the private broker pipe. `test_portable_file_metadata.py` covers parity, denials, link refusal, and response limits. |
| Windows attribute-only directory handles did not prevent renames while listing or publishing | Fixed in local development | The shared adapter requests directory-list access and omits delete sharing when pinning names. Windows tests verify that directory renames fail during listing and atomic output. |
| Reference in-place writes resolved the original path after authorization | Fixed in local development | Guarded `write_file` opens and validates the selected regular file and checks cancellation before truncation. `test_guarded_legacy_write.py` covers creation, replacement in place, caller restrictions, and refused paths. |
| Recursive reference mkdir authorized only the final destination | Fixed in local development | Guarded `mkdir` checks all missing ancestors before creation and dispatches each exact name through a verified parent. See `test_guarded_mkdir.py`. |
| Reference removal could dispatch the original name after authorizing its resolved target | Fixed in local development | Guarded `remove` freezes and authorizes the exact entry name, rejects aliases, and uses a held Windows entry or a Linux held parent for single-entry removal. See `test_guarded_remove.py`. |
| Mixed-action TARL policies need to distinguish guarded paths from requests without a path | Fixed in local development | `IS_TRUE(within_root)` explicitly permits an absent Boolean field in the derived schema. Direct references keep the required-field contract. Guarded file reads, imports and stdout can share a policy. |
| Repeated filesystem payload reads could exceed any single read limit | Fixed in local development | A host-selected cumulative byte allowance covers text, binary and positioned data reads on both ordinary hosts. See [execution controls](EXECUTION_CONTROL.md#cumulative-file-input-budget). |
| Portable aggregate execution budgets for arbitrary allocations, thread pools and subprocess descendants remain open | Requires separate follow-up work | M4 cancellation/resource-accounting API, bounded adapters, process-isolated hostile workload tests. HTTP/process/network/Shadow limits are local, not whole-runtime containment. |
| Guest writes through aliases of annotated native collections | Fixed for supported reference-interpreter writes in 0.9.1 | The runtime checks annotated elements, keys and values before mutation, including across guest calls and optional wrappers. Direct host mutation is a trusted embedding operation. Portable targets still need conformance tests. |
| Named functions accepted wrong scalar or nominal types through dynamic calls | Fixed in local development | Reference and governed Node validate supported declared types after argument assembly and after finalizers, even through Any. Reference entry and exit predicates only see checked values. Fountain constructor inputs are checked before field initializers run. |
| Local module exports could be overwritten through `Any` | Fixed in local development | Reference and governed Node enforce read-only export snapshots on member and indexed assignment. Source namespaces cannot satisfy ordinary dictionary contracts, while exported mutable containers retain their identity and constraints. |
| General static typing is incomplete for dynamic Any and foreign values | Requires separate follow-up work | M3 inference and runtime boundary validation; no claim of whole-program type soundness. |
| Loop variables lost known element/key types and noniterables silently skipped execution | Fixed now in M3.4 | Known iterable descriptors retain element/key identity; E025 rejects known noniterables and native iteration raises for dynamic invalid values. Unknown Any and host iterators retain the documented dynamic/trusted boundary. |
| Explicit annotations could silently fall back to Any | Fixed in local development | The shared checker reports E026 for unknown names and unsupported generic constructors in checked entry files and imports. Known forward declarations and explicit Any remain supported. The reference runtime rejects type checks against nominal definitions that are pending initialization. |
| Filtering and projection required temporary loops or standard-library callbacks | Reservoir, dictionary and ordered set comprehensions work on reference and governed Node | Chained clauses verify dependent sources, per-clause filters, lexical shadowing, cursor cleanup and terminal denial, along with ordered dictionary key admission before value evaluation. |
| Function parameter variance and callable common types erased incompatible possibilities | Fixed now in M3.4 | Contravariant parameters, covariant returns, exact retained alternatives, and checks against every known signature. Source `Callable` annotations also work on both hosts. Lambda result inference uses checked completion paths. Direct lambda invocations infer parameters from arguments and omitted defaults. Mixed callable and noncallable choices retain all known types. Inference for stored callables and quantified generics require separate follow-up. |
| Constructor aliases and nominal instances shared one descriptor | Fixed in 0.9.1; consult its integration record | ConstructorType retains struct/enum constructor identity through aliases, selections, and calls; known instances are not callable and constructor values cannot satisfy instance annotations. Stable fountain constructors check initializer signatures in development. Member access remains gradual. |
| Cascade returned an awaited value while the checker described Task[T] | Fixed in 0.9.1; consult its integration record | Actual result inference covers callbacks, aliases, collections, and pipes; noncallable operands evaluate once. A general runtime Task-value protocol remains separate work. |
| Governed native arguments/receivers/results and callback mutation could invalidate admission | Fixed in 0.9.1; consult its integration record | Bounded registered projection, receiver inclusion, reserved result binding, live snapshot checkpoints, and original policy-context proof binding; final evidence is recorded separately for M3.5. |
| Governed predicates could reorder a dictionary or split shared collections without changing the policy hash | Fixed at checkpoints in local development | Both hosts compare order and sharing during projection. See `test_governed_container_integrity.py`. |
| Mutations hidden between checkpoints and aliases outside the snapshot | Requires separate follow-up work | Define ownership or versioned mutation semantics and test concurrent mutation and restoration. |
| Native profile portability, complete call receipts, and policy namespace migration | Requires separate follow-up work | Define explicit external native adapters and authenticated declaration/code bindings, composite entry/exit receipts, and literal-key/argument/result namespace semantics; preserve current TARL paths meanwhile. |
| Core declarations without initializers could be read at their declared type before a write | Fixed in local development | Core retains the initial none value. The shared checker tracks definite assignment through lexical scopes and continuing branches, and both hosts validate typed writes. |
| PSIA / governance prototype services are excluded from the shipped `utf` package, require undeclared FastAPI/Pydantic/uvicorn, and contain simulated signatures/automatic or keyword-based decisions | Environment/dependency issue and separate follow-up | Keep outside the language authority path. Before activation, replace fake verdict/evidence paths, declare an optional dependency group, require authentication and broker integration, add service tests. No service was started in this task. |
| JSON contracts could not reuse definitions or compose variant record rules | Fixed in local development | The shared validator bounds local references and logical applicators on both hosts. See [schema-checked JSON](GENERAL_PURPOSE_LANGUAGE.md#schema-checked-json-input). |
| Endpoint identity and encoded request targets lacked a shared guest type profile | Fixed in local development | The [portable HTTP URL module](GENERAL_PURPOSE_LANGUAGE.md#portable-http-url-components) shares strict parsing, origin normalization, and bounded UTF-8 component handling across both hosts. |
| DNS address discovery lacked a portable effect boundary | Fixed in local development | Both hosts independently authorize the absolute name before using a bounded, cancelable resolver. See [governed DNS address lookup](GENERAL_PURPOSE_LANGUAGE.md#governed-dns-address-lookup). |
| HTTPS requests could not bind the authorized URL and peer on both hosts | Fixed for portable GET and POST in local development | Both hosts send an authenticated and bounded request to the exact numeric peer. POST binds the media type and exact body digest to the authorization. See [governed HTTPS submission](GENERAL_PURPOSE_LANGUAGE.md#governed-https-submission). |
| UTF-8 file input lacked a bounded lazy line stream | Fixed in local development | Both hosts retain creator and consumer restrictions and authorize access to each chunk and buffered line. See [governed UTF-8 file lines](GENERAL_PURPOSE_LANGUAGE.md#governed-utf-8-file-lines). |
| Lazy stream composition required explicit loops | Fixed in local development | Both hosts support bounded lazy take, map and filter with creator and consumer restrictions, charged demand, and upstream disposal. See [lazy stream operators](GENERAL_PURPOSE_LANGUAGE.md#lazy-stream-operators). |
| Node started a Python broker for each structured data request | Fixed in local development | One launch-owned private broker handles bounded requests serially and performs fresh authority and audit checks. See [private data calls](EXECUTION_CONTROL.md#private-data-calls-on-the-governed-node-host). |
| Guest DNS calls waited synchronously | Fixed in local development for `thirst::async_dns` | Both hosts provide run-owned resolver tasks, independent dispatch and delivery decisions, and explicit cancellation. See [asynchronous DNS tasks](GENERAL_PURPOSE_LANGUAGE.md#asynchronous-dns-tasks). |
| Guest HTTPS requests waited synchronously | Fixed in local development for `thirst::async_https` | Both hosts support pinned GET and POST tasks, fresh delivery checks, and shared DNS/HTTPS capacity. See [asynchronous HTTPS tasks](GENERAL_PURPOSE_LANGUAGE.md#asynchronous-https-tasks). |
| Portable task handling depended on the adapter | Fixed for DNS and HTTPS tasks in local development | Both hosts expose a typed common join, governed readiness, and cancellation through `thirst::tasks`. See [shared task operations](GENERAL_PURPOSE_LANGUAGE.md#shared-task-operations). |
| Waiting on multiple portable tasks required polling in guest code | Fixed for active DNS and HTTPS task groups in local development | `wait_any` waits in the host, rechecks authority for every candidate, and returns an index or timeout. See [waiting on a group](GENERAL_PURPOSE_LANGUAGE.md#waiting-on-a-group). |
| Programs could only wait on the first completion in a task group | Fixed for active DNS and HTTPS task groups in local development | `wait_all` uses one timeout, rechecks every candidate, and leaves results and errors for separate joins. See [waiting on a group](GENERAL_PURPOSE_LANGUAGE.md#waiting-on-a-group). |
| HTTPS clients had to buffer a complete response before processing it | Fixed for portable HTTPS GET streams in local development | Both hosts stream bounded body chunks from one verified peer. Authorization covers the open, every pull and delivery. Early exit closes the worker. See [HTTPS response streams](GENERAL_PURPOSE_LANGUAGE.md#governed-https-response-streams). |
| Network allowances restarted for each adapter operation | Fixed for cumulative dispatch and payload delivery in local development | Both hosts count DNS, HTTPS tasks, buffered requests and stream delivery across the run. The reference host also meters legacy HTTP and socket operations. See [cumulative network budgets](EXECUTION_CONTROL.md#cumulative-network-budgets). |
| Whole-process resource ceilings began inside the language runtime | Windows and Linux CLI containment implemented in local development | The operator can apply a group-wide memory ceiling and wall deadline to `run` and `run-js` using a Windows job or a Linux cgroup v2 user service. Support for other systems remains open. See [Windows process containment](EXECUTION_CONTROL.md#windows-process-containment) and [Linux process containment](EXECUTION_CONTROL.md#linux-process-containment). |
| Repeated integer multiplication could grow unbounded results between execution checkpoints | Fixed for native integer arithmetic in local development | Both hosts use a configurable ceiling on operand and result magnitude and check the product's minimum width before multiplication. See [integer arithmetic limits](EXECUTION_CONTROL.md#integer-arithmetic-limits). |
| Broader TLS streams and hosted catalog discovery remain open | Requires separate follow-up work | M5/M6; an explicit host command can fetch publisher-signed package sources from a selected HTTPS mirror. Locked builds and execution remain offline. Catalog distribution, publisher registration, and automatic key rotation remain open. |
| Retained reference source functions could outlive their verified import lock | Fixed for guest source imports in local development | Recheck the project, lock, runtime and source digest at invocation and mediated effects. See [retained functions](GENERAL_PURPOSE_LANGUAGE.md#retained-functions-from-reference-source-imports) and `test_locked_callables.py`. |
| Host-supplied Python callbacks and manually supplied entry ASTs lack verified defining-source identity | Requires separate follow-up work | M6 provenance for explicit host adapters. Python embedding remains trusted. |
| No complete compiled backend or Python ecosystem compatibility | Requires separate follow-up work | M3-M6 conformance and interoperability plan above. |
| Windows cannot exercise POSIX private-key permission enforcement | Environment/platform issue | Linux release CI is recorded for 0.9.0; repeat the relevant Linux validation for later changes and preserve each platform's skip separately from pass. |
| Independent Competence Register acceptance remains pending | Requires separate follow-up work | Submit current context-contract evidence for independent acceptance; do not rewrite historical FAIL entries into a new review outcome. |

## Change discipline

Before every semantic change: inspect callers, record the failing case, update
the implementation and affected tests/docs, and run focused validation. Then
run the integrated suite. Do not weaken checks to recover a green result.
Version changed artifact formats/methods, document migration, and preserve old
evidence. No new dependency, generated bundle, or declared capability may cross
another project's boundary without explicit source/destination authorization.
