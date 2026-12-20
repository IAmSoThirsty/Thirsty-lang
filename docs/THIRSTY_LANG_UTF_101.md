# Thirsty-Lang UTF 101 (Universal Thirsty Family)

- **Canonical bridge manual for Thirsty-Lang 0.9.25**
- **Python:** 3.11 or later
- **Package:** `thirsty-lang`
- **License:** Apache-2.0
- **Edition:** 2026-12-15

This edition covers governance by default, the static and mutable type contracts,
reference execution limits, the installed Node host, TSCG-B text frames and the
one-use signed stdout shield. It includes the shield's running example, grant
format and stop semantics. The development plan identifies the remaining
language and isolation work. Dated verification records preserve evidence for
the revisions they tested.

Thirsty-Lang is a governance-first programming language family. Its central
execution question is not only "can this code run?" but also "should this action
run under this policy, authority, context, and proof?"

This manual is the end-to-end bridge between a first successful program and the
maintained language, policy, security, and operations references. It deliberately
does not copy every grammar production or API member. The generated single-file
PDF appends the detailed specifications and reference material behind this
bridge.

Use this document to learn the system, select the correct execution path, and
find the authoritative source or test for a claim.

## 1. Document authority and scope

### 1.1 Authority legend

| Label | Meaning |
|---|---|
| **Contract** | Behavior implemented by active source and protected by deterministic tests. |
| **Security contract** | Fail-closed behavior whose test or threat-model evidence is part of the security boundary. |
| **Package surface** | Code, metadata, or commands configured for the `thirsty-lang` 0.9.25 package build. |
| **Operational requirement** | A control that an embedding or deployment must configure; installing the package alone does not satisfy it. |
| **Repository-local** | Material present in the repository but not included in the package build. |
| **Historical** | Evidence or behavior retained to explain a previous release. It does not override the current contract. |
| **Pending acceptance** | Implemented and released behavior whose independent constitutional acceptance is still open in the Competence Register. |

### 1.2 Source hierarchy

When two descriptions differ, use this order:

1. The exact published artifact decides what a user of that artifact received.
2. Active source plus deterministic tests decides current implemented behavior.
3. `pyproject.toml`, package contents, and release workflows decide the shipped
   interface and provenance.
4. Maintained specifications and security documents explain that behavior.
5. Examples and tutorials demonstrate selected paths but do not expand the
   language or security contract.
6. Generated API pages are navigation aids. They do not override source or
   tests.

The primary maintained references are:

- [Language specification](LANGUAGE_SPEC.md)
- [Exact grammar](GRAMMAR.md)
- [Feature and capability matrix](FEATURES.md)
- [Governance runtime model](governance_model.md)
- [Governed native value context](GOVERNED_VALUE_CONTEXT.md)
- [Execution ownership, limits, and cancellation](EXECUTION_CONTROL.md)
- [Signed stdout shields and defensive execution](DEFENSIVE_COMPARTMENTS.md)
- [Feature status and Competence Register](STATUS.md)
- [Offensive threat model](THREAT_MODEL.md)
- [Production deployment requirement](PRODUCTION_DEPLOYMENT.md)
- [Whitepaper](WHITEPAPER.md)
- [Signing and publication model](SIGNING.md)
- [Release and shipping guide](../SHIPPING.md)
- [Security policy](../SECURITY.md)
- [Operational continuity map](operations/CONTINUITY_MAP.md)

### 1.3 Package boundary

The 0.9.25 wheel configuration packages these namespaces:

```text
utf
utf.*
thirsty_lang
```

The wheel also installs the UTF 101 PDF at
`<sys.prefix>/share/doc/thirsty-lang/Thirsty-Lang-UTF-101.pdf`. To locate it
after installation:

```bash
python -c "import sys; from pathlib import Path; print(Path(sys.prefix) / 'share/doc/thirsty-lang/Thirsty-Lang-UTF-101.pdf')"
```

The [0.9.25 PDF](../output/pdf/Thirsty-Lang-UTF-101.pdf) is included in the source archive and wheel.

The canonical import is:

```python
from utf import thirsty_lang
```

`import thirsty_lang` is a compatibility shim to the same implementation.

The top-level `governance/` tree and `src/psia` are **repository-local**. They
are not included in the 0.9.25 Python package build and are not part of its
installed runtime or security boundary. Their presence in a checkout must not
be presented as a capability of a clean PyPI installation.

## 2. The mental model

The shortest accurate model is:

```text
source
  -> lex, parse, and check
  -> governance-required runtime (host compatibility opt-out is explicit)
  -> contracts and capability request
  -> TARL policy evaluation
  -> ALLOW, DENY, or ESCALATE
  -> proof record
  -> optional required durable audit
  -> governed effect only after admission
```

The terms are intentionally separate:

- A **policy** states the decision rules.
- A **context** is the finite JSON input evaluated by those rules.
- A **schema** establishes that the evaluated context has the required shape
  and types.
- A **verdict** is `ALLOW`, `DENY`, or `ESCALATE`.
- A **proof** binds the decision to policy, context, schema, rule, time, and
  optional cryptographic identity.
- An **audit archive** durably persists proof records in a hash-linked chain.
- An **authority** identifies and, in hardened mode, cryptographically
  authenticates who may request the action.
- A **broker** is the single admission point for governed effects and external
  adapters.

These objects are related, but none substitutes for another. In particular, a
proof object is not automatically a signed proof, and a proof is not durable
audit evidence until an attached archive successfully stores it.

## 3. Install and prove provenance

### 3.1 Isolated installation on PowerShell

Place the 0.9.25 wheel in your working directory and create an isolated environment.

```powershell
$ErrorActionPreference = "Stop"

py -3.11 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install --no-cache-dir ./thirsty_lang-0.9.25-py3-none-any.whl
```

On POSIX shells:

```bash
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install --no-cache-dir ./thirsty_lang-0.9.25-py3-none-any.whl
```

Development and analysis extras are explicit:

```bash
python -m pip install -e ".[dev,analysis]"
```

`analysis` adds Z3. It is not required for ordinary parsing, execution, or
policy evaluation.

### 3.2 Verify the installed artifact

```powershell
python -m pip show thirsty-lang
python -c "import importlib.metadata as m; print(m.version('thirsty-lang'))"
Get-Command thirsty,tarl,tarl-lsp,shadow-thirst,tscg,tscg-b,thirst-of-gods |
    Format-Table Name,Source
thirsty --version
tarl --help
```

If a console script is not on `PATH`, invoke the virtual-environment executable
directly, for example:

```powershell
.\.venv\Scripts\tarl.exe --help
```

For a source checkout:

```bash
git clone https://github.com/IAmSoThirsty/Thirsty-lang.git
cd Thirsty-lang
python -m pip install -e ".[dev,analysis]"
```

Do not treat an editable checkout as proof of what the PyPI artifact contains.
Release verification uses a clean environment and the pinned published version.

## 4. Fifteen-minute language path

This path executes ordinary Tier 1 code under the default governance floor.
Pure calculations require no capability grant. Output from guest code does,
including when its source declares `core`.

### Step 1: create `hello.thirsty`

```thirsty
module hello: core

glass greet(name) -> String {
    return "hello, " + name + "!"
}

drink message = greet("Thirsty-Lang")
pour message
```

### Step 2: authorize output and run it

Create `stdout.tarl` with this limited tutorial policy:

```tarl
policy tutorial_output
when action == "write" and target == "stdout" => ALLOW
when true => DENY
```

```bash
thirsty run hello.thirsty --policy stdout.tarl --authority tutorial
```

Expected output:

```text
hello, Thirsty-Lang!
```

### Step 3: add state and repetition

```thirsty
module counter_demo: core

fountain Counter {
    drink count: Int = 0

    glass init(self) {
        self.count = 0
    }

    glass increment(self) -> Int {
        self.count = self.count + 1
        return self.count
    }
}

drink counter = new Counter()
times 3 {
    pour counter.increment()
}
```

Run and format it:

```bash
thirsty run counter.thirsty --policy stdout.tarl --authority tutorial
thirsty fmt --check counter.thirsty
thirsty fmt counter.thirsty
```

### Step 4: inspect other entry points

```bash
thirsty repl
thirsty new sample-project
thirsty doctor
```

The REPL and new projects default to governed execution. The REPL echoes the
result of an interactive submission. A governed batch run of the scaffold
completes with empty stdout. To display its result, change the last line to
`pour main` and run with `--policy stdout.tarl` using the tutorial policy above.
The tutorial uses self-asserted authority and unsigned proofs. Use the hardened
profile below for authenticated identities and signed proofs.

Trusted host compatibility execution requires `--unsafe-core` (or the Python
embedding option `Interpreter(allow_ungoverned=True)`). The CLI discloses the
opt-out and refuses to combine it with policy/security controls. An explicitly
`governed` source declaration retains governance even with host opt-out.

## 5. Fifteen-minute governed path

This first governed example uses a plain local authority string so the policy
flow is visible without provisioning keys. It is a tutorial path, not the
production hardened profile.

### Step 1: create `governed_hello.thirsty`

```thirsty
module governed_hello: governed

glass greet(name) -> String
    requires length(name) > 0
    ensures length(result) > 0
{
    return "governed hello, " + name + "!"
}

drink message = greet("operator")
pour message
```

The function contract makes `greet` a governed function entry. `pour` also
requests the `write` capability for standard output.

### Step 2: create `tutorial.tarl`

```tarl
policy governed_tutorial

when action == "greet" => ALLOW
when action == "write" => ALLOW
when true => DENY
```

Rules are first-match-wins. The final rule is an explicit default-deny control.

### Step 3: run under the policy

```bash
thirsty run governed_hello.thirsty \
    --thirst-level governed \
    --policy tutorial.tarl \
    --authority local-tutorial
```

On PowerShell, backticks may replace the backslashes or the command can be
entered on one line.

### Step 4: prove the denial path

Copy the policy, remove the `write` grant, and run with the restrictive copy.
The governed `pour` must fail closed with exit code 2. A denial is evidence that
the gate executed; it is not a runtime crash.

### Step 5: inspect static obligations without executing effects

```bash
thirsty prove governed_hello.thirsty \
    --policy tutorial.tarl \
    --emit-manifest

thirsty explain-denial governed_hello.thirsty \
    --policy tutorial.tarl
```

`thirsty prove` parses and checks the program and emits obligations. It does not
run program side effects. Its report includes governed calls, sensitive
standard-library calls, required actions and capabilities, contracts, context
schema status, authority and proof requirements, policy/source hashes, audit
requirements, and unresolved gaps.

### Step 6: understand the production difference

The hardened path adds:

- a signed authority claim verified against an authority-issuer public key;
- Ed25519-signed decision proofs;
- an explicit context schema or a complete derived schema;
- a trusted clock for temporal authority;
- durable replay and revocation stores for independent verification;
- an explicitly attached audit archive when durable audit is required;
- a capability broker and path guard for all external effects.

Follow [PRODUCTION_DEPLOYMENT.md](PRODUCTION_DEPLOYMENT.md) for the complete
operator checklist. `--hardened` alone does not create an audit database.

## 6. The exact six-tier family

The Universal Thirsty Family has six implemented tiers.

| Tier | Name | Current role | Primary source |
|---:|---|---|---|
| 1 | Thirsty-Lang | Lexer, parser, checker, interpreter, formatter, modules, package tools, contracts, builds, and primary CLI | `src/utf/thirsty_lang` |
| 2 | Thirst of Gods | Structural deity-contract validation over the real Tier 1 AST, then interpretation or transpilation | `src/utf/thirst_of_gods` |
| 3 | T.A.R.L. | Policy parsing, safe evaluation, schema admission, proof generation/verification, time, audit, broker, and escalation | `src/utf/tarl` |
| 4 | Shadow Thirst | Mutation analysis and `PROMOTE`, `FLAGGED`, or `REJECT` decisions | `src/utf/shadow_thirst` |
| 5 | TSCG | Symbolic constitutional grammar, parsing, canonical spacing, validation, and checksum | `src/utf/tscg` |
| 6 | TSCG-B | Binary frames for UTF-8 TSCG text with CRC32 and SHA-256 integrity | `src/utf/tscg_b` |

The tiers form a family, not six interchangeable authorization gates. TARL and
the capability broker perform policy admission. Shadow Thirst, TSCG, and
TSCG-B contribute analysis or integrity services; they do not independently
authorize a governed effect.

## 7. Tier 1 language bridge

The complete syntax belongs in [GRAMMAR.md](GRAMMAR.md) and
[LANGUAGE_SPEC.md](LANGUAGE_SPEC.md). This section supplies the working mental
map.

### 7.1 Modules and modes

```thirsty
module name: core
module name: governed
module name: strict
module name: pure
```

- `core` selects ordinary language semantics; it cannot disable governance.
- `governed` routes governed calls and capability-bearing effects through the
  configured governance path.
- `strict` rejects uninitialized bindings.
- `pure` rejects mediated external effects, including I/O, clock/randomness,
  imports with effects, and calls through aliases/callbacks. Mutable local
  containers remain supported; this is not a referential-transparency theorem.

Headerless source defaults to governed execution. Unknown modes and lexical or
parse errors fail closed through the runtime, checker, formatter, and public
build paths. Formatting cannot turn recovered source into accepted code.

Defining and calling restrictions combine across retained closures, methods,
aliases, imports, and cascade calls. Every distinct active policy binding must
authorize an effect or governed function entry. Imports also satisfy every
active caller/definer lock. Lockfile import verification does not establish the
defining source identity of arbitrary host-injected foreign callables.

Use `thirsty check main.thirsty` to analyze a portable local source graph.
Its diagnostics use the declaring module's file and line. The checker uses
typed exports from each analyzed dependency at the call site.
Governed Node compilation carries checked annotations and declared effect bounds
into runtime contracts for each module instance. The emitter also uses checked
instructions for console I/O, imports, calls, constructors and pipelines.
Argument and operand evaluation keeps its source order. TARL still checks effects at runtime.
See [type-check a local module graph](GENERAL_PURPOSE_LANGUAGE.md#type-check-a-local-module-graph)
for a three-file example and the locked option. Governed Node builds and
artifact verification use the same dependency-aware check. See
[imported types in governed Node builds](GENERAL_PURPOSE_LANGUAGE.md#imported-types-in-governed-node-builds)
for an imported nominal annotation. Both execution hosts provide read-only
local source module exports, including through `Any`. Exported containers
retain their own mutation contracts. Rebuild Node artifacts that include a
local source import when adopting this behavior.

### 7.2 Bindings and mutation

```thirsty
drink value = 1
drink mut counter = 0
let stable = "fixed"
next_value := 2
counter = counter + 1
```

`let` is immutable. `drink mut` and `:=` establish mutable bindings. Assignment
mutates an existing mutable binding or supported member/subscript target.

### 7.3 Functions, lambdas, and contracts

```thirsty
glass add(a, b) -> Int {
    return a + b
}

drink double = glass(x) -> Int {
    return x * 2
}
```

Known function types accept replacement functions with contravariant parameter
types and covariant return types. A collection or choice containing different
known functions or struct/enum constructors retains each possible signature
internally as
`FunctionUnionType`, displayed as `CallableChoice[...]`. A call must satisfy
every possible signature; this is not overload selection. Nominal declaration
identity is retained. Source `Callable` annotations provide declared function
contracts. An unannotated lambda result is inferred from reachable explicit
returns and implicit completion. When the lambda expression is called
immediately, the checker also uses the supplied arguments and omitted defaults
to infer its parameter types. This applies to a direct pipeline stage as well.
Explicit `Any` and unannotated parameters of stored callables retain gradual
typing. Only annotations establish runtime callable contracts.

Functions, lambdas, morphs, governed functions, methods and fountain
initializers require a value for each parameter without a default.
Both hosts support `morph` as a named transform with typed, named, and default
arguments, lexical capture, and an explicit or final-statement result. Morphs
can be imported from local source modules and run under the ordinary call
limits and effect restrictions.

A fountain without an initializer accepts zero arguments. A leading `self`
receiver does not count as a caller argument. Wrong arity rejects entry before
the body, contracts, policy admission, or fountain field defaults execute.
Argument expressions still evaluate once, in source order, before invocation.
Struct constructors retain their existing exact field-count contract.

Both hosts support [pipes and pipelines](GENERAL_PURPOSE_LANGUAGE.md#pipes-and-pipelines).
The right-hand callable receives one positional argument after both operands
evaluate in order. The call retains ordinary type, effect, and policy checks.

Governed Node builds use checked conditions, loop operands and enum payload
bindings. A `continue` still runs the C-style loop update after any enclosing
`finally` block. Effects in the selected branch or iteration still require
runtime authorization. Compiled `return`, `yield`, `throw`, `spillage` and
`cleanup` use the checker’s resolved operands and bodies. Ordinary failures
enter the first `error` handler. Governance denials and execution stops
bypass handlers and finalizers.

Compiled variable declarations and assignments use checked bindings. Both
hosts evaluate the assigned value before the receiver and index. The runtime
checks writes to a typed collection even through an `Any` alias. A declared
type also applies to the initializer and later assignments. Passing a string
through `Any` into a mutable `Int` binding raises a type error and leaves
the previous integer in place. The [captured write example](GENERAL_PURPOSE_LANGUAGE.md#checking-initializers-and-captured-writes)
shows this behavior on both hosts.

M3.5 rejects duplicate parameter names with E010 in functions, lambdas, morphs,
and methods. Runtime binders raise `TypeError` before parameter binding,
contracts, or bodies, and initializers before field defaults. A duplicate
receiver name must not let policy inspect one object while the body uses another.
Caller argument expressions still evaluate before these invocation guards.

Contracts are executable checks:

```thirsty
glass withdraw(amount) -> Int
    requires amount > 0
    ensures result >= 0
    invariant amount < 10000
{
    return amount
}
```

`requires` is checked before the body. `ensures` is checked after the body with
`result` bound. `invariant` is checked at entry and exit. Method contracts are
design-by-contract even with host Core opt-out. Under the default governance
floor, contracted methods and governed top-level calls also require policy and
authority admission. Contracts do not supply authority themselves.

Named function contracts also run on governed Node. Both hosts check
effective arguments and live snapshots at entry, and validate the actual
return before exit predicates. The Node host sends the entry context through
TARL and binds its positive decision to the same projected values. See
[Portable governed function contracts](GENERAL_PURPOSE_LANGUAGE.md#portable-governed-function-contracts)
for a program and policy that work on both hosts.

For a policy shared by governed calls and ordinary effects, `VALUE_OR` allows
a typed fallback for an absent field and still rejects malformed values.
Both hosts accept an explicit TARL schema. Node binds the schema into its
artifact and checks it again at launch.

#### 7.3.1 Governed native values: M3.5

Governed function and contract-bearing method entry/exit contexts accept exact
JSON values and registered native structs, fountains, and enums through the
bounded `thirsty.native-value.v1` projection. The projector creates independent
JSON data with runtime scope/declaration tokens and declared fields or an enum
variant. Existing JSON argument paths remain; native fields use paths such as
`row.fields.value`. Both explicit `self` and implicit `this` receiver state is
included. The [governed native value contract](GOVERNED_VALUE_CONTEXT.md),
included in this manual's reference corpus, specifies the exact profile.

A governed/contract-bearing parameter named `result` denies before entry
callbacks or the body because exit uses `result` for the actual returned value.
Ordinary uncontracted parameters and nested fields named `result` remain valid.
Entry admits one snapshot and rechecks live values after callback-capable checks
and before execution. Exit takes a fresh snapshot after the body and validates
the result even without an explicit exit predicate. Mutation during authorization
denies; deliberate body mutation does not have to equal the entry snapshot.
Each active policy must admit the same call values. A positive proof must bind
the original composed policy context captured before evaluation; legitimate
registered-source enrichment retains separate evaluated-context checks.
Exit projection and contracts do not introduce a TARL exit-policy decision.

Projection refuses unsupported foreign values, forged native markers, cycles,
invalid layouts, and exceeded limits without conversion/traversal hooks. The
limits are depth 32, 10,000 nodes, 1,048,576 aggregate UTF-8 string/key bytes,
and 4,096-bit integer magnitude. Generated metadata and repeated aliases count
toward the relevant limits. These limits do not bound complete encoded JSON,
registered providers, body execution, or arbitrary host allocation.

A governed call also checks dictionary order and shared collections. If a
predicate replaces one of two references to the same reservoir with a copy,
the handoff fails even if every value compares equal. The check covers only
the current snapshot. It cannot ensure atomicity or detect changes restored
between checks. Native tokens identify declarations locally. They do not
prove portable source provenance. External native handoff validation, composite
call receipts, closure provenance, a full policy namespace, global resource
limits, and rollback remain separate work. An exit denial cannot undo effects
already performed by the body. The Python host remains trusted; this is not
whole-program verification or an OS sandbox.

### 7.4 Control flow

Implemented control-flow families include:

```thirsty
thirsty condition {
    pour "yes"
} hydrated {
    pour "no"
}

for item in items {
    pour item
}

refill condition {
    // while-like loop
}

refill (item in items) {
    // for-each form
}

refill (drink i = 0; i < 10; i = i + 1) {
    // C-style form
}

times 3 {
    pour "again"
}
```

For-each iterables are checked in the enclosing scope before the immutable loop
binding is introduced. `Reservoir[T]` yields `T`, `Dict[K, V]` yields `K`, and
strings yield strings. Known noniterables produce diagnostic `E025`; dynamic
noniterables raise a runtime `TypeError` instead of silently skipping the loop.
Runtime iteration uses the host iteration protocol, preserving order, a single
iterable evaluation, and per-iteration scopes. Host-provided iterators remain
part of the trusted embedding boundary.

A reservoir, ordered set or dictionary comprehension can chain `for` clauses, each with
an optional `thirsty` filter. Each source can use earlier bindings and each
filter runs before the next source. For a tested example on both hosts, see
[chaining comprehension clauses](GENERAL_PURPOSE_LANGUAGE.md#chaining-comprehension-clauses).

[Combine operators](GENERAL_PURPOSE_LANGUAGE.md#combine-operators) evaluate both
operands. They support Boolean conjunction and disjunction, shallow dictionary
merges, and reservoir concatenation on both hosts.

[Guarded expressions](GENERAL_PURPOSE_LANGUAGE.md#guarded-expressions) evaluate
one condition first and evaluate their value only on the true path. Both hosts
return `none` on the false path.

The C-style `refill` form desugars to initialization plus a while-like loop;
a declaration used as its counter is made mutable by the parser.

### 7.5 Fountains, members, and subscripts

```thirsty
fountain Account {
    drink balance: Int = 0

    glass init(self) {
        self.balance = 0
    }

    glass credit(self, amount) {
        this.balance = this.balance + amount
        return this.balance
    }
}

drink account = new Account()
drink values = [10, 20, 30]
values[1] = account.credit(values[1])
```

A fountain name can serve as an instance type. For example,
`glass open() -> Account { return new Account() }` declares the returned
instance type. Both hosts enforce declaration identity in typed bindings,
arguments, results, and collection writes.

Use `Account()` to supply an account and `Account` to pass the factory.
For example, `drink account: Account = Account` reports E021 because the
value is `Constructor[Account]`. The [factory example](GENERAL_PURPOSE_LANGUAGE.md#passing-a-factory-as-a-value)
shows how to accept a factory and check the instance it returns.

A direct call, `new` or a pipeline through an immutable constructor alias
checks the initializer's parameter types, names and defaults. `Account(3)`
reports E030 because `Account` takes no caller arguments. Both hosts check
dynamic inputs before running field defaults. See the
[ticket example](GENERAL_PURPOSE_LANGUAGE.md#checking-fountain-constructor-arguments).

Source methods support explicit leading `self` and implicit `this`. Explicit
leading `this` is a host-created AST convention only; the parser rejects the
reserved keyword as a source parameter. A remaining method parameter named
`this` reports E901 and fails runtime binding. A nonleading `self` remains an
ordinary parameter, with the actual receiver separately bound and included as
`this`. Lists, dictionaries,
and strings support indexed reads; lists and dictionaries support assignment
where appropriate. Bounds and invalid index types are checked.

On both the reference and governed Node hosts, declare a fountain generator method with
`glass* name(...) -> Unfold[T]` and use `yield` to produce an item.
The method call binds the receiver and checks its arguments. Each
traversal runs a fresh activation and reads the receiver's live fields.
Entered cleanup runs on ordinary exit, with the method, caller and
consumer effect restrictions in force. An `init` method cannot be a
generator. A method with a governance contract supplies its receiver under
the explicit receiver name or `this`. Constructors validate supplied arguments
before field default expressions run. Assigning a value to an annotated field
checks the annotation. An unset field still starts at `none`.

Use `fountain Name implements Iterable` to make a fountain a loop or comprehension source. Its
zero-argument `iterate` method supplies an `Unfold`, either by yielding items or by
returning a producer. The method and receiver restrictions stay active during
the traversal, including when the returned producer was created elsewhere.

A project can keep a local catalog of versioned source dependencies. Its catalog hashes each release and
records requirements. `thirsty lock` selects a compatible graph and seals
it in a v3 lock. Locked programs import packages with `import "pkg::counter" as counter`.
Use an explicit alias and grant import on the selected file's canonical
path. For signed catalogs, the project pins Ed25519 publisher keys by package name in its manifest.
Lockfile v4 verifies each selected release signature and its source digest on both hosts, including
transitive dependencies. Use thirsty package-fetch with an HTTPS mirror to acquire selected signed
source bytes before refreshing the lock. See the general-purpose guide for the catalog and manifest format.

The M3.5 checker distinguishes struct/enum constructors from their instances
using `ConstructorType`. Aliases and collection selections retain that identity;
known aliases can also resolve nominal instance annotations. Ordinary calls and
`new` check constructor signatures: struct fields supply parameters, while an
enum takes one argument whose variant value is checked at runtime. Constructor
values cannot satisfy instance annotations. Calling a known instance, including
through `new`, reports E031. Struct field access requires an instance and enum
variant access requires the constructor or its known alias. Fountain member
access and unknown foreign values remain gradual.

### 7.6 Error and asynchronous structure

```thirsty
spillage {
    drink result = cascade perform_work()
    return result
} error (problem) {
    pour problem
} cleanup {
    pour "cleanup"
} finally {
    pour "finished"
}
```

`spillage`, `error`, `cleanup`, `finally`, `throw`, and `cascade` provide the
structured error and asynchronous vocabulary used by Tier 1 and validated more
strictly by Thirst of Gods.

Cascade awaits completion and yields the value. In M3.5 the checker uses that
actual result type, including known returned callbacks and nested collections,
instead of wrapping it in `Task[T]`. Invalid dynamic callees reject after the
callee and argument expressions evaluate once; they are not evaluated again on
the error path. Errors and caller/definer governance restrictions still
propagate. DNS and HTTPS return opaque handles. A known `Task[Any]` is
still a task, so the checker rejects direct calls and field access. Use
[shared task operations](GENERAL_PURPOSE_LANGUAGE.md#shared-task-operations)
to join or cancel it. The reference host's M4.1 execution layer
transfers ownership to a worker for the first cascade and runs nested
cascades on that worker. Governed Node completes the same call on its
current execution stack. Both hosts share the caller's finite limits across
nested calls. Cancellation and execution stops bypass
guest spillage and prohibit further guest finalizers. Host cleanup must occur
after the run unwinds. See [EXECUTION_CONTROL.md](EXECUTION_CONTROL.md).

### 7.7 Types and implementation limits

Runtime/checker types include `Int`, `Float`, `Bool`, `String`, `Void`, `Any`,
`Error`, `Quenched`, `Reservoir`, `Task`, `Result`, `Governed`, function types,
and internal enum/struct/interface/generic forms. M3.5 adds distinct constructor
descriptors and includes them in known callable choices without introducing
source callable-annotation syntax.

Use `Tuple[T]` for an immutable sequence whose elements all match `T`. A bare
`Tuple` checks the sequence kind and accepts any element type. Build tuples
with the `thirst::collections` module. The reference and governed Node hosts
check dynamic values at typed bindings, assignments, fields and function
boundaries.

```thirsty
import "thirst::collections" as collections

glass first(values: Tuple[Int]) -> Int effects [] {
    return values[0]
}

drink sizes: Tuple[Int] = collections.tuple([8, 13, 21])
pour first(sizes[1:])
```

The call prints `13`. Indexing and iteration use the element type. Slices keep
the tuple type. A tuple's slots are immutable. Mutable values stored in those
slots keep their identity and obey any nested type constraint.

In a governed call, TARL sees the tuple under a distinct native marker and
can inspect its ordered `items` array. Both hosts include the projection in
the call snapshot and its proof hash. See
[tuple data in governed calls](GENERAL_PURPOSE_LANGUAGE.md#tuple-data-in-governed-calls)
for a portable example and its policy. The offline verifier can also
reconstruct tuple arguments containing binary files using `tuple_paths`
in the call manifest. See [binary members of archived tuples](GENERAL_PURPOSE_LANGUAGE.md#verify-binary-members-of-archived-tuples).

Current limits retained from 0.9.0:

- An unannotated function return type is `Any`.
- Supported collection annotations accept nested type arguments; this is not
  a complete polymorphic generic type system.
- Fountain inheritance or mixin syntax is not implemented.
- Enum variants do not carry parsed payload types.
- Interface signatures parse, but execution and checking reject declarations
  until interface conformance is implemented.
- `morph` does not parse a return annotation.
- Bare `!` is invalid; use `not`.
- Semicolons are generally optional, except where the grammar uses them as
  structural separators such as a C-style `refill` header.

### 7.8 Expression behavior

The implementation precedence, lowest to highest, is:

1. assignment
2. pipe and thirst
3. `or`
4. `and`
5. comparisons and `is` type tests
6. `+` and `-`
7. `*`, `/`, `%`
8. arrow, `||`, and `^`
9. member access, calls, and subscripts

On the reference interpreter and governed Node, `value is Type` checks a
portable scalar or an initialized enum, struct, interface, or fountain. A success
can narrow an immutable binding before a typed operation. See
[runtime type tests](GENERAL_PURPOSE_LANGUAGE.md#runtime-type-tests).

In Tier 1, `^` and `||` require Boolean operands. The pipe tokens `|>` and bare
`|` are both recognized. With a known callable on the right, pipes and `->`
check the left operand as one argument against every possible signature and
infer the joined return type. M3.5 retains struct/enum constructor identity
through aliases and known function/constructor alternatives; every possible
signature must accept the call. A stage that can be a function or a string
retains both choices. Use `is String` on an immutable binding and call the
function in the `hydrated` branch. A direct call before narrowing reports E031.
With the string selected, `|` and `|>` return the input and `->` returns the
string. The result type includes this fallback. See the example under
[Choosing a pipeline stage](GENERAL_PURPOSE_LANGUAGE.md#choosing-a-pipeline-stage).

## 8. Modules, standard library, and project files

### 8.1 Imports

```thirsty
import "thirst::json" as json
import "thirst::fs" as fs
```

The reference host registers 36 standard modules. Governed Node shares
33 of them. These names use the `thirst::` prefix shown above.

| Shared modules | Names |
|---|---|
| Collections and iteration | `collections`, `iter`, `range`, `reservoir` |
| Numbers and time | `decimal`, `statistics`, `time`, `timezone` |
| Text and formats | `text`, `grapheme`, `casing`, `binary`, `csv`, `json`, `toml`, `yaml`, `tscgb` |
| Logging and tests | `log`, `test` |
| Files and host data | `fs`, `file_chunks`, `file_lines`, `path`, `env`, `sqlite` |
| Networking and tasks | `url`, `dns`, `async_dns`, `https`, `async_https`, `https_stream`, `tasks` |
| Cryptography | `crypto` |

The reference host also provides `http`, `process` and `net`.
Four shared modules have smaller Node dictionaries.
Node omits `time.sleep`, `fs.write_file`, `env.set`, `env.all` and the live
SQLite calls `connect`, `query`, `execute` and `close`. Both hosts expose
`sqlite.query_snapshot` and the two atomic file writers.

Each import creates a fresh dictionary. The shared entries retain their
relative order. Select a function by name when writing portable code.
The following example requires permission to import both modules and
write to stdout.

```thirsty
import "thirst::collections" as c
import "thirst::decimal" as dec
pour c.keys(dec)
drink ops = c.dict(c.items(dec))
drink convert = ops["from_int"]
pour convert(23)
```

The first line lists the decimal functions in order, starting with
`parse`, `from_int` and `to_int`. The second prints `23`. A copied
function retains its permission checks.

Both hosts provide the global functions `length`, `contains`, `split`,
`abs`, `min`, `max`, `push`, `pop`, `size` and `get`. The reference
registry also includes `flood`, `condense` and `evaporate`. It reserves
`strain`, `transmute` and `distill` as unsupported built-in calls.

### Edit a TOML configuration

Both hosts can read and write configuration tables in memory. Importing
the module grants no file access. Allow the import and standard output to
run this example.

```thirsty
import "thirst::toml" as config
drink settings = config.parse("port = 8080")
settings["port"] = 8081
pour config.dump(settings)
```

The result is `port = 8081`. Parsing uses six sequence units and writing
the text uses eleven. Both operations share the run's allowance. A duplicate
key raises a recoverable error. An exhausted allowance stops execution.
Use quoted strings for dates you intend to send to a JSON consumer.

### Edit a YAML configuration

Import `thirst::yaml` and allow standard output to run this example on
either host. The module accepts flat scalar mappings and JSON documents.

```thirsty
import "thirst::yaml" as y
drink settings = y.parse("workers: 3")
settings["workers"] = 4
pour y.dump(settings)
```

The program prints `{"workers": 4}`. Parsing takes nine sequence units and
dumping the result takes 14. Use JSON syntax for nested lists and mappings.
The output preserves Unicode text. File access requires its own permission.
See the [portable YAML subset](GENERAL_PURPOSE_LANGUAGE.md#portable-yaml-subset)
for accepted values, size limits and failure handling.

### Check a versioned JSON record

After an authorized `thirst::json` import, `parse_checked` can pin a version
with `{"type":"integer","const":2}` and restrict units with
`{"enum":["ms","s"]}`. Mark both fields as required. A mismatch returns
no record and spends no result units. See the
[versioned record example](GENERAL_PURPOSE_LANGUAGE.md#pin-a-record-version-and-its-unit)
for validation costs, number precision and nested values.

### Validate a batch before processing it

For an array such as `[2,"build","review"]`, use `prefixItems` for the
version and `items` for the remaining step names. Set `minItems` to
require the header. Set `uniqueItems` to true to reject duplicates.
Use `contains` with `minContains` and `maxContains` to count matching
entries across the whole array. The [ordered batch example](GENERAL_PURPOSE_LANGUAGE.md#validate-an-ordered-batch)
checks the data on both hosts. Effects still require policy approval.

### 8.2 Sensitive capability map

The reference host classifies 61 functions in
`SENSITIVE_STDLIB_CAPABILITIES`. A grant to import a module permits
access to its dictionary. Calling a protected function requires the
applicable action and target.

| Namespace | Mapped actions |
|---|---|
| `thirst::fs` | `read_file`, `read_bytes`, `exists`, `list_dir` as `read`. `write_file`, `write_file_atomic`, `write_bytes_atomic`, `mkdir`, `remove` as `write`. |
| `thirst::file_chunks`, `thirst::file_lines` | Each module's `read` requires a file-specific `read` grant. |
| `thirst::time` | `now`, `epoch_ms` require `read`. `sleep` requires `execute`. |
| `thirst::crypto` | `random_bytes`, `uuid4` require `read`. |
| `thirst::path` | `absolute`, `relative` require `read`. |
| `thirst::dns`, `thirst::async_dns` | `lookup` and the asynchronous `begin`, `join` use `network`. |
| `thirst::https`, `thirst::https_stream` | `get` on either module and `https.post` use `network`. |
| `thirst::async_https` | `begin_get`, `begin_post`, `join` use `network`. |
| `thirst::tasks` | `join`, `ready`, `wait_any`, `wait_all` recheck the network authority associated with the tasks. |
| `thirst::http` | `get`, `post`, `put`, `delete` as `network` |
| `thirst::net` | TCP/UDP connect, listen/bind, accept, send, receive, and close as `network` |
| `thirst::env` | `get`, `all` as `read`; `set` as `write` |
| `thirst::process` | `run`, `exit` as `execute`; `args`, `pid` as `read` |
| `thirst::log` | `info`, `warn`, `error`, `debug` as `write` |
| `thirst::test` | `describe`, `it` as `write` |
| `thirst::sqlite` | `connect`, `execute`, `close` as `write`; `query` as `read` |

Both hosts check the full message when authorizing a log or test report.
A denial names the method and omits the message.
The original decision proof can contain the matched policy condition.
See [private output diagnostics](GENERAL_PURPOSE_LANGUAGE.md#private-output-diagnostics).

Other classified exports have no ambient host capability. For example,
`tasks.cancel` retires an existing task without reading its result.
Embeddings must review additional adapters and route external effects
through the broker.

Guarded removal on the reference and Node hosts opens exactly one named file
or empty directory under the applicable host rules. The Node policy grants
`write` on `thirst::fs.remove:<relative path>`. The active operator audit
archive remains protected. See [Guarded removal](GENERAL_PURPOSE_LANGUAGE.md#guarded-removal)
for runnable commands and platform behavior.

### 8.3 Package manager scope

`thirsty add`, `thirsty lock`, and `thirsty audit` manage manifest and lock integrity. Version 2 records local source dependencies. Version 3 also records resolved catalog sources and transitive dependencies. Version 4 authenticates selected catalog releases against the publisher keys pinned in the manifest.

Use `thirsty package-fetch ORIGIN` to download signed package sources from a selected HTTPS mirror. The command verifies publisher signatures and downloaded source hashes before publishing any source file. Lock creation and `thirsty run --locked` work offline using local source bytes. See [Offline package catalogs](GENERAL_PURPOSE_LANGUAGE.md#offline-package-catalogs) for signing, trust pins, and governed Node examples.

### Runtime error locations

The reference interpreter and newly built governed Node programs report the
guest source filename, line, and column for an uncaught ordinary runtime
error. A failure in a local dependency identifies that dependency relative
to the entry directory. Look for a location such as
`at "table/report.thirsty":2:12` on standard error. Use `thirsty run --trace`
when you also need the reference host traceback. Terminal governance
denials and execution stops use their existing diagnostics.

### Write a governed log message

```thirsty
import "thirst::log" as log
log.info("ready")
```

Both hosts print `[INFO] ready` followed by a newline when policy permits
the `thirst::log` import and the write to `thirst::log.info:ready`.
That line uses 13 bytes of the stdout budget. The other methods are
`warn`, `error` and `debug`. Each method returns `none` on success.

### Run a test on both hosts

```thirsty
import "thirst::test" as checks
checks.assert_eq(2 + 3, 5)
checks.it("ready")
```

Permit the import of `thirst::test` and the write to `thirst::test.it:ready`.
The assertion succeeds silently. The final call prints a check mark and
the word `ready`. Change the expected value to `6` to see a failure before
the report. See [governed tests](GENERAL_PURPOSE_LANGUAGE.md#governed-tests)
for callback checks and the complete policy.

## 9. All seven installed CLIs

The following is the 0.9.25 command family. Use each command's `--help` for
all flags and positional arguments.

### 9.1 `thirsty`

Subcommands:

```text
run
contain
repl
fmt
new
check
build
verify-js
node-release
run-js
shield-stop
shield-renew
shield-report
shield-inbox
shield-ack
prove
explain-denial
govern
add
audit
lock
package-sign
package-fetch
perimeter
verify-binary-admission
doctor
lsp
docs
```

Notes:

- `audit` here audits dependency-lock integrity. TARL archive audit is under
  `tarl audit`.
- `lsp` launches the TARL policy language server by default. Use
  `thirsty lsp --language thirsty --stdio` for the Thirsty source language server.
- `prove` and `explain-denial` are static and do not execute effects.
- `docs` generates the repository documentation site surface; this maintained
  manual and its manifest-driven PDF remain the canonical integrated guide.

#### Thirsty source language server

Configure an LSP client for the `thirsty-lang` language ID and the `.thirsty`
file extension. Launch the server with the installed `thirsty` executable
and the arguments `lsp --language thirsty --stdio`.

```text
thirsty lsp --language thirsty --stdio
```

The server publishes the lexer, parser, and checker diagnostics for each
open buffer. It uses UTF-16 editor positions and includes the buffer version.
When the buffer closes, the server clears its diagnostics. The editor's
outline can navigate variables, types, functions, and nested declarations.

The server analyzes the text sent by the editor. It uses URIs as document
identifiers and leaves loading files, validating dependency closures, and
executing programs to commands such as `thirsty check` and `thirsty run`.
The compiler source size limit applies to each buffer. A session supports
up to 64 open buffers and returns up to 2,048 symbols per document.

The UTF extension for Cursor and VS Code launches this server for Thirsty
source documents in trusted workspaces. Set `thirstyLang.compilerPath` in the
editor's User settings to the absolute path of the installed compiler. The
extension displays diagnostics in Problems and declarations in the outline.

### 9.2 `tarl`

Subcommands:

```text
eval
parse
verify
lint
audit
keygen
revoke
explain
test
analyze
```

`tarl audit` has three subcommands:

```text
verify-chain
checkpoint
query
```

`tarl analyze` modes are exactly:

```text
coverage
shadows
conflicts
equiv
refines
```

`tarl keygen` roles are exactly:

```text
authority-issuer
proof-signer
time-authority
```

### 9.3 `tarl-lsp`

`tarl-lsp` has no subcommands. It runs the TARL JSON-RPC language server over
standard input/output. Its command-line options are `--help` and `--version`.

### 9.4 `shadow-thirst`

Subcommands:

```text
check
visualize
```

### 9.5 `tscg`

Subcommands:

```text
parse
canonical
checksum
validate
list
```

### 9.6 `tscg-b`

Subcommands:

```text
encode
decode
stream
```

`encode` writes a binary frame. `decode` accepts a hexadecimal frame argument
or binary standard input. `stream` decodes concatenated frames from hexadecimal
input or standard input.

### 9.7 `thirst-of-gods`

Subcommands:

```text
run
check
transpile
```

`transpile --target` accepts exactly `thirsty` or `js`.

## 10. TARL policy fundamentals

TARL is Thirsty's Active Resistance Language. It evaluates explicit rules and
produces one of three verdicts:

```text
DENY < ESCALATE < ALLOW
```

`DENY` is the default. `ESCALATE` is not an implicit ALLOW; promotion requires
the separately configured quorum path.

### 10.1 Basic policy

```tarl
policy access_control v1

when user.role == "admin" => ALLOW
when action == "delete" and resource == "critical" => ESCALATE
when true => DENY
```

Rule syntax is:

```text
when <condition> => ALLOW|DENY|ESCALATE [for: <duration>]
```

Policy support also includes:

- `EXTENDS` and `RESTRICTS` relationships;
- `INCLUDE` by name or file with optional alias;
- `STOP`;
- `valid_from`, `valid_until`, `supersedes`, and `on_expiry` metadata;
- succession with `if_unresolved_after` and `revert_to`;
- policy sets using `UNION`, `INTERSECT`, or `MAJORITY` plus a default verdict.

Malformed rules, dates, and durations are rejected. `on_expiry` cannot grant
`ALLOW`.

### 10.2 Safe expressions

TARL expressions support:

- `and`, `or`, and `not`;
- comparisons and strict membership;
- arithmetic and unary minus;
- nested dotted paths;
- list/set-like literals;
- registered sources;
- safe functions and quantifiers;
- explicit temporal built-ins.

Safe functions include `MATCHES`, `STARTS_WITH`, `ENDS_WITH`, `CONTAINS`,
`ELAPSED_SINCE`, `LEN`, `LOWER`, and `UPPER`.

TARL's expression algebra is deliberately stricter than Tier 1 runtime
truthiness:

- Boolean operators require resolved Boolean operands.
- Both Boolean operands are validated even when one would decide the result.
- Every supplied `ALL` or `ANY` element is validated.
- Empty quantifier collections provide no authorization evidence and fail
  closed.
- Integers and floats may compare numerically; strings never coerce to numbers.
- Non-finite numeric operands or results fail closed.
- Missing or malformed paths cannot enter comparisons, membership, functions,
  or ordinary Boolean algebra.

## 11. The authoritative context contract

### 11.1 One representation

TARL policy expressions use dotted **paths**. `prepare_context()` normalizes
dotted, nested, and equivalent mixed caller input into canonical nested JSON.

Policy:

```tarl
when user.role == "admin" => ALLOW
```

Authoritative context:

```json
{
  "user": {
    "role": "admin"
  }
}
```

Representation identity:

```text
tarl.context.nested-json.v1
```

Normalization:

```text
algorithm: tarl.context.dotted-path-expansion
version: 1
path model: nested objects
conversion evidence: original/canonical hashes and algorithm identity
```

A flat dotted key normalizes to the same canonical object:

```json
{
  "user.role": "admin"
}
```

An equal mixed representation also normalizes to that canonical object:

```json
{
  "user.role": "admin",
  "user": {
    "role": "admin"
  }
}
```

A contradictory mixed representation is a representation conflict, never a
choice between competing values:

```json
{
  "user.role": "guest",
  "user": {
    "role": "admin"
  }
}
```

### 11.2 Resolution is typed

Every path lookup has one of four states:

```text
RESOLVED(value)
MISSING
TYPE_ERROR
REPRESENTATION_CONFLICT
```

Only `RESOLVED` carries an ordinary expression value. The other states
short-circuit policy evaluation to a fail-closed decision with an explicit
reason.

This distinction is constitutional:

```text
missing is not false
invalid is not false
unresolved is not evidence
```

A resolved Boolean false remains valid and distinguishable:

```json
{
  "feature": {
    "enabled": false
  }
}
```

### 11.3 Accepted value domain

Caller contexts and registered-source values must be finite JSON values:

- objects with string keys;
- arrays;
- strings;
- Booleans;
- integers and finite floating-point values;
- null.

Duplicate object keys, NaN, infinity, cycles, tuples, sets, and arbitrary
Python objects are rejected. Callers cannot provide reserved temporal,
internal, or `source:*` fields.

### 11.4 Command-line evaluation

```bash
tarl parse access.tarl

tarl eval access.tarl \
    --context '{"user":{"role":"admin"}}' \
    --json
```

The following must deny because the representation is invalid:

```bash
tarl eval access.tarl \
    --context '{"user.role":"admin"}' \
    --json
```

## 12. Schema, verdict, proof, and audit

These four layers are intentionally independent.

| Layer | Question answered | Failure meaning |
|---|---|---|
| Context schema | Did the exact evaluated representation contain the required fields and types? | Policy rules do not run; fail closed with `DENY` or configured `ESCALATE`. |
| Verdict | Which rule decided this request? | No matching authoritative grant means no effect. |
| Proof | Can the decision be bound to policy, context, schema, rule, time, and signer? | The verdict may be diagnostic but is inadmissible for a consumer requiring those bindings. |
| Audit archive | Was the proof durably appended to a hash-linked history? | If persistence is configured as required, failure downgrades the decision to `DENY`. |

### 12.1 Context schemas

Schema kinds are exactly:

```text
string
int
float
number
bool
list
dict
```

Boolean is not accepted as `int` or `number`, despite Python's internal type
relationship.

An explicit schema may use the full canonical form:

```json
{
  "status": "explicit",
  "representation": {
    "id": "tarl.context.nested-json.v1",
    "path_model": "nested-objects",
    "normalization": "none"
  },
  "on_violation": "DENY",
  "fields": [
    {
      "name": "user.role",
      "kinds": ["string"],
      "required": true
    },
    {
      "name": "risk",
      "kinds": ["number"],
      "required": false
    }
  ]
}
```

`on_violation` cannot be `ALLOW`. Unknown kinds, duplicate fields, unknown
metadata, representation mismatch, or requested normalization are rejected.

The proof-obligation loader also accepts the documented compact field mapping,
then normalizes it into the canonical schema model:

```json
{
  "fields": {
    "user.role": "string",
    "risk": {
      "kind": "number",
      "required": false
    }
  }
}
```

When static schema derivation is incomplete, provide an explicit schema rather
than loosening the evaluator. A differing policy-text override receives its own
derived schema; the runtime does not silently reuse the base policy's derived
schema.

### 12.2 Positive verdict admissibility

`tarl eval` can return a raw `ALLOW` for diagnostic use. A load-bearing broker
or governed runtime accepts positive authority only when the explicit or
complete derived schema passed and that result is bound into the proof for the
exact representation evaluated.

This is the governing rule:

> A positive policy verdict is inadmissible as advancement authority unless the
> exact context representation used for schema validation is the same
> representation evaluated by the policy engine and bound into the proof.

No conversion may occur silently.

### 12.3 Proof binding

A TARL proof records or binds, as applicable:

- policy hash;
- original and canonical/evaluated context hashes;
- context representation identity;
- normalization algorithm and version;
- conflict status;
- schema fingerprint, representation, and validation status;
- matched rule and condition;
- verdict and evaluation trace;
- evaluation time and expiry;
- signing algorithm, key ID, and signature.

HMAC is a symmetric compatibility mechanism. Ed25519 is the asymmetric
attribution path and is required by hardened execution.

Proof verification requires signatures by default. `--allow-unsigned` is an
explicit local-inspection option, not a production authorization mode.

### 12.4 Registered sources

Registered sources are the one explicit context transformation. Their values
are injected under trusted top-level `source:<name>` fields. Callers may not
submit those fields themselves.

A source-injected proof preserves both original and evaluated context hashes.
Verification requires the exact original context and the exact evaluated
context. Removing only valid top-level source additions must reproduce the
original request.

### 12.5 Durable audit

`TarlAuditArchive` is SQLite-backed and hash-links records. It is not
automatically created by `--hardened`.

A production embedding that requires durable audit must attach the archive to
the same runtime and enable required persistence:

```python
from utf.tarl.archive import TarlAuditArchive

with TarlAuditArchive("audit.db") as archive:
    runtime.set_archive(archive).set_require_audit(True)
    interpreter.attach_tarl(runtime)
    # Evaluate governed work while the archive remains open.
```

Checkpoint and verify the chain head:

```bash
tarl audit checkpoint --db audit.db --out audit-head.txt
tarl audit verify-chain --db audit.db --checkpoint audit-head.txt
tarl audit query --db audit.db --verdict DENY --json
```

Store the checkpoint outside the runtime host's silent rewrite authority. A
locally re-linked truncated database cannot be detected without a trusted
external head.

### Unicode grapheme clusters

On both the reference and governed Node hosts, import `thirst::grapheme`
to split, count or slice Unicode 17.0 extended grapheme clusters. The
import requires TARL admission. Use `grapheme.slice(text, 0, 8)` to keep
up to eight clusters, or `grapheme.slice(text, 1, -1)` to omit the first
and last. A slice preserves combining marks and emoji joiners with their
clusters. Ordinary String indices and lengths still use scalar values.
[Namespace reference](GENERAL_PURPOSE_LANGUAGE.md#unicode-grapheme-clusters)

## 13. Hardened policy operation

### 13.1 Trust roots

Three Ed25519 roles are defined:

```bash
tarl keygen authority-issuer --key-id issuer-1 --out issuer.key
tarl keygen proof-signer --key-id signer-1 --out signer.key
tarl keygen time-authority --key-id time-1 --out time.key
```

Private files are written with restrictive permissions where the platform
supports them. Prefer file flags over legacy hexadecimal key material on argv:

```text
--authority-key-file
--sign-proofs-file
--ed25519-key-file
```

### 13.2 Hardened CLI shape

After an authority issuer has minted a signed claim, the execution shape is:

```bash
thirsty run app.thirsty \
    --thirst-level governed \
    --hardened \
    --policy policy.tarl \
    --context-schema context-schema.json \
    --authority-token authority-token.json \
    --authority-key-file issuer.key.pub \
    --sign-proofs-file signer.key
```

Hardened mode fails closed unless the authority claim authenticates and every
governed gate can create an Ed25519-signed proof.

### 13.3 Independent proof verification

```bash
tarl verify proof.json \
    --policy policy.tarl \
    --ed25519-key-file signer.key.pub \
    --ed25519-only \
    --context-file context.json \
    --max-age 300 \
    --now 2026-08-02T12:00:00Z \
    --replay-db replay.db \
    --revocation-store revocations.db \
    --json
```

For a registered-source proof, also provide:

```text
--evaluated-context-file evaluated-context.json
```

Verification checks proof structure, signature, policy identity, trace,
context and schema coherence, temporal bounds, freshness, revocation, and
replay according to the configured controls. A second verification against the
same replay database is expected to fail as reuse.

### 13.4 Time and expiry

Temporal authority is explicit:

- CLI evaluation requires a timezone-aware `--now` for policy windows,
  time-bound verdicts, `CURRENT_*`, or `ELAPSED_SINCE`.
- A configured runtime clock that is missing, malformed, naive, or fails
  verification produces a denial. It does not fall back to host time.
- `valid_until` is an exclusive cutoff.
- A proof expires at the earlier of the effective policy cutoff or matched-rule
  duration.
- `on_expiry` cannot grant `ALLOW`.

Example:

```bash
tarl eval temporal.tarl \
    --context '{"user":{"role":"admin"}}' \
    --now 2026-08-02T12:00:00Z \
    --json
```

### 13.5 Revocation and replay

```bash
tarl revoke sha256:<policy-hash> \
    --store revocations.db \
    --reason "policy retired"

tarl revoke --store revocations.db --list --json
```

In-memory replay or revocation state is process-local and disappears on
restart. Production verification uses durable stores shared by all relevant
workers.

### 13.6 Broker and path guard

The `CapabilityBroker` is the single intended admission surface for
in-language sensitive calls and out-of-language FFI, subprocess, MCP, agent,
and tool adapters. An adapter that performs the effect without
`broker.require(...)` is outside the governed boundary.

Filesystem operations should also use a `PathGuard` configured with allowed
roots. It resolves canonical paths before the effect so traversal and symlink
escapes fail closed. Concurrent hostile filesystem mutation can race path
checking and opening; OS confinement remains necessary for that threat model.

### 13.7 ESCALATE and quorum

`ESCALATE` remains non-authorizing until `QuorumResolver` validates:

- the signed proof and exact policy/rule;
- the exact original request context;
- the exact evaluated context for registered-source proofs;
- passed authoritative schema binding;
- timezone-aware trusted time and signed expiry;
- maximum age and replay enforcement;
- distinct approver identities and key material;
- Ed25519 approvals over the digest of the complete proof artifact.

Approval count alone does not repair an invalid or stale proof.

## 14. Builds and governance loss

`thirsty build` targets are exactly:

```text
llvm-ir
llvm-obj
llvm-exe
llvm-asm
llvm-jit
js
wasm-pyodide
```

The governed JavaScript profile runs checked guest code on Node and delegates
stdout to the installed TARL capability broker. Repeated output in an ordinary
run can share one broker process. Each `pour` still requires permission before
evaluating its operand and again before writing. If a reply is lost, the host
stops without repeating the write. Put the policy under host control.
For example, grant `when action == "write" and target == "stdout" and authority == "reader" => ALLOW`
and use `when true => DENY` as the fallback.

```bash
thirsty build governed_app.thirsty --target js --policy policy.tarl
thirsty run-js governed_app.js --policy policy.tarl --authority reader
```

When you print a struct, both ordinary hosts show its name and fields,
such as `Row(name='water', count=4)`. A function prints as `<callable>`.
Calling it explicitly prints its return value when passed to `pour`.
Nested values spend the same output allowance, including quotes, separators
and the final newline. If a record cannot fit, the host stops before writing
that record. Earlier lines can remain visible.

Rebuild ordinary governed JavaScript after the output formatting change.
The adjacent source and selected policy must reproduce the compiled artifact.
The ordinary Node profile uses a host-asserted subject. A governed module
containing a single `shield` block has a signed, one-use stdout profile on both
hosts. Build it with a policy and run it with `--authority-token` and
`--authority-key-file`. Its manifest lists the source, block and record grant
scopes. The holder can call `surrender()` and the embedding host can stop
further dispatch. In local development, the embedding supervisor can bind
an opaque input and route it to a named recipient with a signed release grant
and a TARL release policy. A managed shield can also send a one-use incident
report to its designated supervisor for review. See [opaque shield inputs](DEFENSIVE_COMPARTMENTS.md#opaque-inputs-and-recipient-specific-release)
and [bounded peer-report inbox](DEFENSIVE_COMPARTMENTS.md#bounded-peer-report-inbox).
The [read-only shield file adapter](DEFENSIVE_COMPARTMENTS.md#read-only-shield-file-input)
can pass approved UTF-8 snapshots to the data-report program under separate
read and release grants. Use the [disclosure policy review](DEFENSIVE_COMPARTMENTS.md#review-widening-of-a-disclosure-policy)
to compare the old and proposed authorization rules and replay a wider
decision. The [disposable source store](DEFENSIVE_COMPARTMENTS.md#qualify-promotion-in-a-disposable-source-store)
qualifies exact draft promotion with separate worker and reviewer grants.
Compatibility builds require explicit `--allow-governance-loss` and reject shields.

The manifest is mandatory and is persisted before executable output or
toolchain launch; `--emit-manifest` is retained for compatibility. Failed
disclosure prevents emission. A later build failure can leave a disclosure,
which is not evidence of successful compilation. `--allow-governance-loss` is not a
production-preservation feature; it is an explicit statement that the target
does not provide the source runtime's governed-execution guarantee.

A release operator can sign a governed Node build with a dedicated Ed25519
artifact-signer key. The adjacent `app.js.sig.json` authenticates the exact
JavaScript. Supply an independently trusted public key to `verify-js` to check
a delivery, or to `run-js` to require the signature before launching Node.
The launch still checks the source and policy and enforces TARL authority.
See [signed governed Node artifacts](GENERAL_PURPOSE_LANGUAGE.md#signed-governed-node-artifacts).

A deployment operator can also require an exact release approval with
the Node release channel. Activate a reviewed signed build with its digest
and expected previous generation. The channel refuses other builds, and
restoring an earlier approval creates a new recorded generation. See
[operator-approved Node release channels](GENERAL_PURPOSE_LANGUAGE.md#operator-approved-node-release-channels).

The deployment operator can suspend future launches through a release
channel and later resume with an exact reviewed signed build. A suspension
records its reason and generation. See
[suspension and recovery](GENERAL_PURPOSE_LANGUAGE.md#suspend-and-resume-a-release-channel).

Additional target limits:

- `llvm-ir` emits a constant entrypoint for the `closed-scalar-i32/v1` profile.
  It evaluates bounded closed scalar expressions and local function calls at
  build time, checks signed-i32 intermediates, and rejects dynamic input,
  division, effects, and statement control flow. The Int `main` binding becomes
  the process return value, subject to OS exit-code conventions. Functions are
  not exported as a callable LLVM ABI.
- `llvm-obj`, `llvm-exe`, `llvm-asm`, and `llvm-jit` require appropriate LLVM
  or Clang tools such as `llc`, `clang`, or `lli`.
- JavaScript supports scalar/array expressions, directly declared functions,
  declarations, assignments, and returns. Unsupported statements and host calls
  fail before emission. Sequence repetition has a 1,000,000-element/code-unit
  limit. Standalone compatibility JavaScript retains its own display formatting
  for `main`. Governed batch runs require explicit `pour` and stdout permission.
- All targets reject uninitialized strict-mode declarations before emission.
- `wasm-pyodide` emits an HTML/Pyodide wrapper that retrieves an exact package
  version and checks the expected bundled `utf` Python-source fingerprint before
  importing the language. Different source is rejected even at the same version.
  The fingerprint excludes the browser Python ABI and native dependencies.
  Local bootstrap tests do not establish successful browser installation.

`src/utf/examples/compiler_scalar.thirsty` is the supported build example used
by the Compose `build-js` service. The interpreter greeting example uses `pour`,
which the JS backend explicitly rejects.

Never infer policy enforcement from a build manifest that explicitly records
governance loss.

## 15. Higher tiers

### 15.1 Thirst of Gods

Thirst of Gods validates a Tier 1 AST for four structural signals:

1. At least one fountain with an `init` method.
2. At least one cascade, with every cascade inside a spillage body that has a
   handler.
3. At least one spillage handler.
4. At least one cleanup block.

Diagnostics are `G001` through `G004`. A program that does not satisfy the
complete deity contract is not executed by the Gods runtime path.

```bash
thirst-of-gods check program.thirstofgods
thirst-of-gods run program.thirstofgods
thirst-of-gods transpile program.thirstofgods --target thirsty
```

### 15.2 Shadow Thirst

Shadow Thirst evaluates mutations with six analyzers:

1. Plane isolation
2. Determinism
3. Resource estimation
4. Purity spring
5. Memory evaporation
6. Canonical convergence

A critical analyzer failure yields `REJECT`. Only noncritical failures yield
`FLAGGED`. A clean analysis yields `PROMOTE`.

Canonical convergence uses scope-aware structural comparison, optional Z3
reasoning with explicit Int-input assumptions, and bounded scalar sampling.
Free names retain identity; unsupported closure/import binding forms keep exact
names. Sampling permits no host calls and enforces source/AST/depth/step/value
limits. Failed input vectors cause abstention rather than being discarded.

The separate admission engine advances from released 0.2.0 through M3.1's 0.3.0
to 0.4.0 with v4 convergence methods in M3.2. In addition to strict
AST modeling, Boolean and integer result sorts now remain distinct. It
reports PROVEN, OBSERVED, VIOLATED, UNKNOWN, or INAPPLICABLE evidence and an
ELIGIBLE, FLAGGED, or REJECTED decision. Under its default policy, sampled
agreement or a symbolic result requiring unverified input assumptions cannot
establish eligibility. An absent invariant is INAPPLICABLE. These records never
authorize execution or modification of canonical state.

Default record verification rejects superseded engines/proof methods. Python
`record.verify(key, historical=True)` can verify historical hash/signature
integrity, explicitly without current semantic assurance. Verification does not
independently replay the recorded analysis.

```bash
shadow-thirst check mutation.thirsty
shadow-thirst visualize mutation.thirsty
shadow-thirst admit mutation.thirsty --record admission.json
shadow-thirst verify-admission admission.json
```

### 15.3 TSCG

TSCG has nine core symbols:

| Symbol | Source meaning |
|---|---|
| `COG` | cognition or reflection |
| `DNT` | prohibition or restriction |
| `SHD` | recommendation or guidance |
| `INV` | invariant or constant |
| `CAP` | capacity or boundary |
| `QRM` | quorum or consensus |
| `COM` | command or directive |
| `ANC` | anchor or foundation |
| `RFX` | reflex or self-reference |

Extended symbols are `SAFE`, `ING`, `LED`, `MUT`, `SEL`, `QRM_LINEAR`, and
`QRM_STATIC`.

Expressions use `$SYMBOL`, parentheses, pipeline `->`, conjunction `^`, and
disjunction `||`. Pipeline has lower precedence than the combine operators.

```bash
tscg parse '$COG ^ $SAFE -> $LED'
tscg canonical '$COG^$SAFE->$LED'
tscg validate '$COG ^ $SAFE'
tscg checksum '$COG ^ $SAFE'
tscg list
```

Canonicalization currently normalizes the parsed spacing and structure.
`checksum` hashes the exact input text, not the canonicalized text.

### 15.4 TSCG-B

TSCG-B frames raw UTF-8 text:

```text
magic "TSGB"       4 bytes
version            1 byte
flags              1 byte
payload length     2 bytes, big endian
payload            N bytes, UTF-8
CRC32              4 bytes
SHA-256             32 bytes
```

Guest programs on the reference and governed Node hosts can import `thirst::tscgb` for the v1 text profile. Its `encode` accepts up to 65,535 UTF-8 bytes. Its `decode` requires precisely one zero-flag frame as native bytes or a list of integer octets and preserves the exact text. The import uses the ordinary TARL import gate. Encoding and decoding work inside `effects []` after the import. See the portable example in [General Purpose Language](GENERAL_PURPOSE_LANGUAGE.md#portable-tscg-b-text-frames).

The [portable CSV library](GENERAL_PURPOSE_LANGUAGE.md#portable-csv-records)
parses and writes in-memory text rows on both hosts, including quoted
multiline fields. The report example shows separate TARL grants for the CSV
import, file input, atomic publication, and stdout.

Use `thirst::fs.write_bytes_atomic` to save a frame and `thirst::fs.read_bytes`
to reopen it on either host. Each file operation requires its own TARL effect
grant. See [Binary files](GENERAL_PURPOSE_LANGUAGE.md#binary-files) for the
permissions and a complete example. For files larger than one bounded
window, use [positioned binary file reads](GENERAL_PURPOSE_LANGUAGE.md#positioned-binary-file-reads)
to process chunks on both hosts.

The minimum frame is 44 bytes. The decoder verifies magic, version, declared
length, CRC32, and SHA-256. `StreamDecoder` buffers partial input and can
resynchronize on frame magic.

The module also exposes opcode helper functions, but `pack_text` and the CLI
frame raw UTF-8 payload bytes. Do not describe CLI frames as base-23 opcode
payloads.

## 16. Production, security, and release receipts

### 16.1 What the release evidence proves

The v0.8.6 release is anchored by:

| Receipt | Recorded value |
|---|---|
| Release commit | `60f226a69059b5803b0035f037d09e6f7f9c45a2` |
| Annotated tag | `v0.8.6` |
| Tag object | `d89bbbc80a165ab6340cbe7855dfd6af2b086d1a` |
| Branch CI | run `30756636768`, success |
| Tagged validation and PyPI | run `30756676570`, success |
| Multi-architecture container | run `30756676576`, success |
| Local release gate | 1,463 passed, 1 skipped, 22 subtests |
| Local line coverage | 90.60 percent, with a 90 percent CI floor |
| Published Python artifact | clean environment installed `thirsty-lang==0.8.6` and reproduced the context matrix |
| Authoritative image | `ghcr.io/iamsothirsty/thirsty-lang:0.8.6` |
| Image platforms | `linux/amd64`, `linux/arm64` |
| GHCR manifest digest | `sha256:6f3f516b8e979437dd414373afe581716b8c890dc4758b8675cbbcad9b94b13c` |
| Preserved 0.8.5 evidence manifest | `4DD3E6A4CF017E3E34A25C62A398D29A6F93D279890C4CCDF2A4528C6333F8D5` |

Docker Hub remains stale at 0.8.1 and is not an authoritative 0.8.6 source.

### 16.2 What the release evidence does not prove

The receipts establish the tested and published release state. They do not:

- make an arbitrary embedding production-ready;
- provision deployment keys, durable stores, a path guard, or an audit sink;
- prove that a governance-losing build target preserves the runtime;
- satisfy independent constitutional acceptance by themselves.

The Competence Register keeps `CR-TARL-ALLOW` and `CR-TARL-DENY` at PASS. The
released repair does not by itself change `CR-CONTEXT-COHERENCE` or
`CR-CONTEXT-RESOLUTION-INTEGRITY`; both remain critical FAIL pending independent
acceptance and continue to block the register's listed load-bearing authority.

### 16.3 Continuous and release gates

The maintained workflows cover:

- Python 3.11 and 3.12;
- Ruff;
- mypy over `utf`;
- pytest with at least 90 percent coverage;
- executable shipped examples;
- production acceptance;
- wheel installation and all seven console entry points;
- tag-to-package version agreement;
- distribution build and metadata validation;
- PyPI upload;
- multi-architecture GHCR build, pull, version, and demo smoke tests.

Publication uses the GitHub `release` environment and a scoped PyPI API token
for 0.8.6. PyPI Trusted Publishing and publish attestations were not active for
this release. Optional OpenPGP artifact signing is separate from TARL Ed25519
proof signing. See [SIGNING.md](SIGNING.md).

## 17. Migration from 0.8.5 to 0.8.6

Versions through 0.8.5 must not be used for load-bearing authorization with
dotted context paths. In 0.8.5, an unresolved path could collapse to ordinary
Boolean false. Negation or inequality could then turn resolution failure into
an illegitimate `ALLOW`.

### 17.1 Upgrade the artifact

```bash
python -m pip install --upgrade --no-cache-dir thirsty-lang==0.8.6
python -c "import importlib.metadata as m; print(m.version('thirsty-lang'))"
```

### 17.2 Convert caller data to the one accepted representation

Before:

```json
{"user.role":"admin"}
```

After:

```json
{"user":{"role":"admin"}}
```

Use the shared `prepare_context()` implementation at every boundary. Equivalent
forms normalize; contradictions fail closed. Record original and canonical
hashes, algorithm ID, version, and conflict status before using normalized
output as authority. Do not add a competing normalizer in an adapter.

### 17.3 Revalidate every policy family

Permanent coverage should include:

- flat dotted key only;
- nested object only;
- simple identifier ALLOW;
- simple identifier DENY;
- flat and nested values equal;
- flat and nested values conflicting;
- missing intermediate object;
- intermediate value of the wrong type;
- missing-path equality, inequality, negation, membership, safe-function, and
  Boolean comparisons;
- a real resolved Boolean false;
- schema result compared with evaluator result;
- proof hash checked against the representation actually evaluated.

Exercise the matrix through direct `SafeExpr`, policy evaluation, `TarlRuntime`,
`tarl eval`, context schema validation, proof obligations, proof creation and
verification, broker/governed runtime, and any embedding-specific adapter.

### 17.4 Reissue proof and verification expectations

0.8.6 positive proofs bind the original/canonical context, representation,
normalization, conflict, and schema-validation metadata. Treat positive legacy
proofs lacking coherent metadata as inadmissible for load-bearing authority.

Also account for the 0.8.6 strictness changes:

- eager validation of both Boolean operands and every quantifier element;
- rejection of empty quantifier collections as authorization evidence;
- strict finite JSON and strict expression type algebra;
- per-policy derived schemas for policy overrides;
- canonical lowercase signature encoding and complete replay identity;
- explicit original/evaluated contexts for registered sources;
- timezone-aware trusted time with no configured-clock fallback;
- proof-bound quorum promotion with freshness and replay controls;
- strict temporal cutoffs and expiry.

### 17.5 Preserve historical evidence

The 0.8.5 reproduction files and manifest are historical security evidence.
Do not rewrite them to match 0.8.6. Add new release evidence separately.

## 18. Troubleshooting

### `tarl` or another CLI is not found

Activate the correct virtual environment. On Windows, try the direct path:

```powershell
.\.venv\Scripts\tarl.exe --help
```

Confirm package identity with `python -m pip show thirsty-lang` and
`Get-Command tarl`.

### `user.role` denies even though the JSON contains an admin

Use nested JSON:

```json
{"user":{"role":"admin"}}
```

A flat key named `user.role` is accepted by the shared normalizer. If a run
denies, inspect missing fields, conflicts, malformed paths, schema requirements,
and the exact policy. A contradictory nested value must not select a winner.

### Missing data makes an inequality or `not` expression deny

This is expected. Missing, wrong-type, and conflicting values do not become
false. Supply valid context or redesign the policy to require explicit
presence; do not weaken the evaluator.

### The schema is incomplete

Static derivation cannot infer every safe-function or collection element type.
Provide an explicit `--context-schema` whose paths, types, representation, and
normalization match the actual evaluated context.

### `tarl eval` requests `--now`

The policy uses a temporal window, time-bound verdict, `CURRENT_*`, or
`ELAPSED_SINCE`. Supply a timezone-aware ISO-8601 value such as:

```text
2026-08-02T12:00:00Z
```

### An unsigned proof does not verify

Signature verification is secure by default. Register the correct signer key.
Use `--allow-unsigned` only for deliberate local inspection, never to promote a
positive verdict to production authority.

### A registered-source proof asks for two contexts

Supply the exact original request context and exact post-injection evaluated
context. This proves that only registered source fields transformed the
request.

### A proof verifies once and fails the second time

If a replay guard or `--replay-db` is configured, the second presentation is a
replay and should fail.

### Hardened execution denies despite an ALLOW rule

Check all independent requirements:

- authenticated authority token;
- trusted issuer public key;
- authority grant for the capability;
- Ed25519 proof-signer private key;
- policy and admissible schema-bound context;
- trusted time for temporal use;
- broker/path guard configuration where required;
- required audit persistence if enabled.

A raw policy `ALLOW` cannot compensate for a missing authority or proof.

### No audit rows appear in hardened mode

This is expected unless the embedding attached `TarlAuditArchive` to the exact
runtime. Add `set_archive(...)`; if persistence is mandatory, also add
`set_require_audit(True)`.

### A build refuses

For the governed Node target, supply `--policy` and resolve the source or
policy diagnostic. Launch the resulting artifact with `thirsty run-js`.
Other targets that drop governance require the explicit compatibility flag.

### TARL analysis reports that Z3 is unavailable

Install the analysis extra:

```bash
python -m pip install "./thirsty_lang-0.9.25-py3-none-any.whl[analysis]"
```

### LLVM object, executable, assembly, or JIT build fails

Install the required `llc`, `clang`, or `lli` tools and confirm they are on
`PATH`. The emitted `.ll` file can still be inspected independently.

### `--locked` refuses to run

Run `thirsty audit` first. Check the reported source, runtime, and manifest
against the changes you intended. Restore unexpected changes. If the change
was intentional, run `thirsty lock`, inspect the new lockfile, and audit it
again before running with `--locked`. Locked runs use local source bytes.
For a missing signed package, see section 8.3 for the separate fetch step.

A retained reference function still belongs to the project and source
inventory that defined it. Reload the module after an intentional change.
See [retained functions](GENERAL_PURPOSE_LANGUAGE.md#retained-functions-from-reference-source-imports).

### Strict or pure mode rejects an otherwise valid program

Strict mode requires initialized bindings. Pure mode rejects mediated effects,
including `pour`, `sip`, `print`, and effectful standard-library calls through
aliases or callbacks.
Select the module mode that matches the intended contract.
Imports still require policy permission in pure mode, including imports of
deterministic libraries. The standard-library inventory records whether each
export directly requests a mediated effect. Functions without ambient effects
can mutate guest data or invoke callbacks. Active restrictions still apply
inside those callbacks.

### An imported core file requires policy

File imports inherit live caller restrictions so imported top-level effects and
returned functions remain gated. Source semantics cannot detach a module from
those requirements, and file execution bypasses the global module cache.

### Docker behavior does not match the published package

Verify the exact versioned GHCR image and digest. Do not use the stale Docker
Hub 0.8.1 image as evidence for 0.9.25. Verify publication of the requested image
separately before using it.

## 19. Glossary

| Term | Meaning in Thirsty-Lang 0.9.25 |
|---|---|
| Authority | Identity requesting governed action; hardened authority is a verified signed claim, not a raw string. |
| Broker | Central admission point for governed effects and external adapters. |
| Canonical context | Deterministic nested finite-JSON snapshot used for evaluation and hashing. |
| Capability | Named action such as `read`, `write`, `network`, `execute`, import, or governed function entry. |
| Conflict | Ambiguous or contradictory context representation; never resolved by choosing a value. |
| Context | Request data evaluated by TARL. Caller context uses nested JSON only. |
| Context schema | Required path/type contract checked before policy evaluation and bound into positive proofs. |
| Core mode | Ordinary Tier 1 execution without governed policy admission. |
| DENY | Fail-closed verdict; the default. |
| ESCALATE | Non-authorizing verdict requiring a separately verified quorum path. |
| Governed mode | Runtime mode in which governed calls and mapped effects require policy and authority. |
| Governance loss | Build output cannot preserve governed runtime semantics; must be disclosed explicitly. |
| Hardened mode | Posture requiring authenticated authority and Ed25519-signed proofs at every governed gate. |
| MISSING | Typed resolution state indicating that a path is absent; not Boolean false. |
| Path guard | Canonical filesystem-root confinement used before governed file effects. |
| Policy | TARL source containing ordered rules and metadata. |
| Proof | Decision artifact binding policy, context, schema, rule, verdict, time, and optional signature. |
| Proof obligation | Static report of the authority, policy, schema, capability, and contract evidence a program will require. |
| REPRESENTATION_CONFLICT | Typed resolution state for incompatible context shapes or values. |
| RESOLVED | The only context lookup state that carries an expression value. |
| Replay guard | State that makes configured proof presentations single-use. |
| Registered source | Trusted explicit addition under `source:<name>` whose transformation is proof-bound. |
| Schema fingerprint | Deterministic hash of the canonical context schema. |
| TARL | Thirsty's Active Resistance Language, Tier 3. |
| TSCG | Symbolic Constitutional Grammar, Tier 5. |
| TSCG-B | Integrity-checked binary TSCG text frame, Tier 6. |
| TYPE_ERROR | Typed resolution state indicating a path crossed an invalid intermediate value. |
| Trusted clock | Verified timezone-aware time provider used for temporal authority. |
| Verdict | TARL result: `ALLOW`, `DENY`, or `ESCALATE`. |

## 20. Source and test traceability

This table points from the major manual claims to the active implementation and
regression surfaces. Paths are relative to the repository root.

| Area | Source authority | Test or operational evidence |
|---|---|---|
| Package version, extras, scripts, included namespaces | `pyproject.toml`; `src/thirsty_lang/__init__.py` | package smoke tests; release workflow package-smoke job |
| Lexer and keywords | `src/utf/thirsty_lang/token.py`; `lexer.py` | `tests/test_thirsty_lang.py`; `tests/test_language_features.py`; `tests/test_language_fixes.py` |
| Parser, modes, precedence, fail-closed governed parsing | `src/utf/thirsty_lang/parser.py` | `tests/test_threat_model_parser_fail_closed.py`; language regression suites |
| Checker, contracts, core/governed call boundary | `src/utf/thirsty_lang/checker.py` | `tests/test_governance_maximal.py` |
| Interpreter, capability gates, imports, runtime values | `src/utf/thirsty_lang/interpreter.py` | `tests/test_gate_fail_closed.py`; `tests/test_threat_model_file_imports.py`; `tests/test_review_0_8_1.py` |
| Standard library and sensitive map | `src/utf/thirsty_lang/module_system.py` | `tests/test_gate_fail_closed.py`; `tests/test_threat_model_capability_broker.py`; `tests/test_proof_obligations.py` |
| Static proof obligations and manifests | `src/utf/thirsty_lang/proof_obligations.py` | `tests/test_proof_obligations.py`; `tests/test_threat_model_build_outputs.py` |
| Main CLI and build targets | `src/utf/thirsty_lang/cli.py` | `tests/test_cli.py`; `tests/test_cli_build.py`; `tests/test_threat_model_build_outputs.py` |
| TARL parser and SafeExpr | `src/utf/tarl/core.py` | `tests/test_tarl.py`; `tests/test_peer_review_0_8_1_tarl_regressions.py` |
| Context representation and typed resolution | `src/utf/tarl/context.py` | `tests/test_tarl_context_resolution_integrity.py`; `tests/fixtures/tarl_context_coherence/` |
| Schema parsing and validation | `src/utf/tarl/schema.py` | `tests/test_tarl_context_security_boundaries.py`; `tests/test_threat_model_context_schema.py` |
| TARL runtime, cache, sources, proof creation | `src/utf/tarl/runtime.py` | `tests/test_tarl_context_security_boundaries.py`; `tests/test_tarl_proof.py`; `tests/test_threat_model_failclosed.py` |
| Proof structure and verdict lattice | `src/utf/tarl/spec.py` | `tests/test_tarl_proof.py`; `tests/test_tarl_temporal.py` |
| Proof verification | `src/utf/tarl/verifier.py` | `tests/test_tarl_proof.py`; `tests/test_threat_model_proof_strictness.py`; `tests/test_threat_model_replay.py` |
| Durable replay and revocation | `src/utf/tarl/durable.py` | `tests/test_durable_state.py` |
| Audit archive | `src/utf/tarl/archive.py` | `tests/test_threat_model_audit_chain.py`; `tests/test_production_acceptance.py` |
| Authority and deployment keys | `src/utf/tarl/authority.py`; `keystore.py` | `tests/test_threat_model_authority.py`; `tests/test_production_acceptance.py` |
| Trusted time | `src/utf/tarl/clock.py`; temporal logic in `runtime.py` and `verifier.py` | `tests/test_threat_model_clock.py`; `tests/test_tarl_temporal.py` |
| Broker and path confinement | `src/utf/tarl/broker.py`; `pathguard.py` | `tests/test_threat_model_broker.py`; `tests/test_broker_unified_gate.py`; `tests/test_threat_model_pathguard.py` |
| ESCALATE and quorum | `src/utf/tarl/escalation.py` | `tests/test_threat_model_lint_quorum.py` |
| TARL CLI and LSP | `src/utf/tarl/cli.py`; `lsp.py` | `tests/test_cli_tarl_hardening.py`; TARL LSP tests |
| Thirst of Gods | `src/utf/thirst_of_gods/core.py`; `cli.py` | `tests/test_thirst_of_gods.py`; `tests/test_verifiers.py` |
| Shadow Thirst | `src/utf/shadow_thirst/core.py`; `cli.py` | `tests/test_shadow_thirst.py`; `tests/test_verifiers.py` |
| TSCG | `src/utf/tscg/core.py`; `cli.py` | `tests/test_tscg.py` |
| TSCG-B | `src/utf/tscg_b/core.py`; `cli.py` | `tests/test_tscg_b.py` |
| Production acceptance | Runtime sources above | `tests/test_production_acceptance.py`; `.github/workflows/smoke.yml` |
| Python publication | `pyproject.toml`; `.github/workflows/release.yml` | run `30756676570`; clean PyPI install receipt |
| Container publication | `Dockerfile`; `.github/workflows/docker.yml` | run `30756676576`; GHCR digest receipt |
| Security register and adversary model | `docs/STATUS.md`; `docs/THREAT_MODEL.md` | C001-C073 test references and preserved 0.8.5 evidence manifest |

## 21. Validation commands

For a source checkout with development extras installed:

```bash
ruff check src tests
mypy -p utf
python -m pytest tests/ -q --cov=utf --cov-report=term-missing --cov-fail-under=90
python -m build
python -m twine check dist/*
```

Run narrow security matrices during TARL work:

```bash
python -m pytest tests/test_tarl_context_resolution_integrity.py -q
python -m pytest tests/test_tarl_context_security_boundaries.py -q
python -m pytest tests/test_tarl_proof.py -q
python -m pytest tests/test_threat_model_lint_quorum.py -q
python -m pytest tests/test_production_acceptance.py -q
```

Passing repository tests is necessary release evidence, but published-artifact
acceptance still requires a clean install of the exact version and execution of
the release-specific matrix.

## 22. Where to continue

- Learn exact syntax in [GRAMMAR.md](GRAMMAR.md).
- Read semantic contracts in [LANGUAGE_SPEC.md](LANGUAGE_SPEC.md).
- Check whether a claim is implemented in [STATUS.md](STATUS.md).
- Review attacker paths in [THREAT_MODEL.md](THREAT_MODEL.md).
- Understand the broker and authority flow in
  [governance_model.md](governance_model.md).
- Prepare an embedding with
  [PRODUCTION_DEPLOYMENT.md](PRODUCTION_DEPLOYMENT.md).
- Verify release provenance with [SHIPPING.md](../SHIPPING.md) and
  [SIGNING.md](SIGNING.md).
- Review release history in [CHANGELOG.md](../CHANGELOG.md) and
  [CONTINUITY_MAP.md](operations/CONTINUITY_MAP.md).

Security reports should be sent privately to
`FounderOfTP@thirstysprojects.com` as described in
[SECURITY.md](../SECURITY.md).

---

- **Document identity:** Thirsty-Lang UTF 101 (Universal Thirsty Family), 0.9.25 edition
- **Canonical context representation:** `tarl.context.nested-json.v1`
- **Default governed verdict:** `DENY`
**Package build boundary:** `utf`, `utf.*`, and compatibility package
`thirsty_lang`
