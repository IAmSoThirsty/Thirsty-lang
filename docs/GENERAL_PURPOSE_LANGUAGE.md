# General Purpose Language

Thirsty-Lang 0.9.25, 15 December 2026. This reference describes the language
contracts shared by the checker and interpreter, the installed workloads and
the subset available on the governed Node host. The reference runtime enforces
typed mutable aliases and cooperative execution limits. Both hosts provide
one-use signed stdout shields. [Development plan](DEVELOPMENT_PLAN.md) ·
[Implementation qualification](operations/LANGUAGE_DEVELOPMENT_QUALIFICATION_20261118.md) ·
[Shield contract](DEFENSIVE_COMPARTMENTS.md)

## Identifying the running build

`thirsty --version` and `tarl-lsp --version` identify the imported language
package. A wheel uses its own installation record. A source checkout or
editable install uses the version in its adjacent `pyproject.toml`. When
ownership is ambiguous or the version is unavailable, both use the version
stamped into the code. Generated documentation, the Chimera release resource
and browser launchers use the same value. A browser launcher also checks the
installed runtime's source fingerprint before running a program.

## Execution control: M4.1

Every interpreter has finite default limits: 1,000,000 execution steps, a
30-second cooperative deadline, 64 nested bound callable entries, and 1 MiB
of guest stdout. Host `ExecutionLimits` values or CLI `--max-steps`,
`--timeout-seconds`, `--max-call-depth`, and `--max-stdout-bytes` configure
these limits. A zero stdout allowance stops the first attempted publication.
Source mode and
`--unsafe-core` cannot disable them. Calls, imports, callbacks, and cascades
share prior work and the tightest joined caller/definer limits until the outer
run finishes. A new host submission starts a fresh run.

One logical run owns its interpreter/import graph. Competing host calls fail
before changing scopes or modes. Same-thread reentry works, while nested
`interpret` restores the enclosing mode. Cascade transfers ownership to a
worker and returns its awaited result; nested cascades run on that worker to
avoid pool starvation. Governed functions, morphs, and fountain methods resolve
free names from their defining environments, including contract predicates.

`Interpreter.cancel()` signals the active run. After its existing call or
future finishes, `close()` releases the idle graph's scheduler. Closing active
work raises `ExecutionBusyError`; the host must cancel and await it first.
`with Interpreter(...) as interpreter:` owns this lifecycle. Borrowed TARL
runtimes and external handles have their own lifecycle.

REPL submissions execute once and retain checked declarations for subsequent
static checking. `.clear` resets that history and environment. Runtime failure
requires `.clear` before further execution; already performed effects are not
rolled back. Accepted source modes remain active across submissions.

See [EXECUTION_CONTROL.md](EXECUTION_CONTROL.md) for exact counter, cancellation,
scope, lifecycle, and compatibility contracts. Steps and time checkpoints do
not preempt blocking Python or bound a single allocation. Frontend and memory
budgets, total adapter cancellation, owned host module caches, process isolation,
and complete target portability remain unfinished. Current integration evidence
belongs to [the M4.1 record](operations/M4_EXECUTION_CONTROL_VERIFICATION.md).

## Governance First Language, Security Default

The reference interpreter, `thirsty run`, and REPL require governance without
an enabling flag. Arithmetic, collections, and other computation without
mediated effects can run without a policy. Imports, `pour`/`print`, `sip`, and
sensitive library operations need an allowing policy decision. Even an import
of a computation-only standard library is an explicit import operation.
Allowing a namespace does not grant its file, network, process, or other effects.

Module headers specify semantics. `core` retains ordinary initialization,
`strict` rejects uninitialized declarations, and `pure` additionally refuses
mediated external effects. None grants permission to bypass host governance.
An explicit `governed` declaration retains its governance floor. Caller and
defining-function restrictions both apply through language calls, methods,
callbacks, imports, aliases, and cascades; selecting a weaker callee cannot
cancel a governed or pure caller's restrictions.

Trusted hosts can explicitly choose compatibility execution using
`Interpreter(allow_ungoverned=True)` or `thirsty run --unsafe-core file.thirsty`
and `thirsty repl --unsafe-core`. The CLI discloses the choice and rejects
combining it with policy/authority, locks, hardened mode, signing, required
audit, or an explicit governed request. Stronger source/caller restrictions
still apply. `--thirst-level core` by itself does not opt out.

`thirsty new project` creates governed source and matching project metadata.
Its calculation runs with empty stdout. To publish the result, make the last
line `pour main` and supply a policy allowing `write` on `stdout`. Reference
and Node batch runs both require an explicit effect to publish guest values.
The REPL echoes the final value for the interactive operator. Policies,
authenticated credentials, proof signers, and required audit archives are
explicit host configuration.

Lexical and parser failures retain failure provenance and cannot become a
successful partial program, including in explicit compatibility execution.
The source formatter preserves line and nested block comments. It checks the
parsed program and the comments before writing and reports a nonzero status
for missing files or a failed check. Source tooling reads and
writes UTF-8 independently of the host's text locale.

These are language/runtime boundaries. They do not establish OS isolation,
global memory/time limits, whole-program type safety, or the provenance of
arbitrary Python values a trusted embedding host injects.

## Ordinary data and functions

```thirsty
module report: governed
import "thirst::collections" as c
import "thirst::json" as json

drink rows = [{"category": "books", "units": 2}, {"category": "books", "units": 3}]
glass units(row) { return row.units }
drink report = {"orders": length(rows), "units": c.sum(c.map(units, rows))}
pour json.stringify(report)
```

Save that program as `report.thirsty` and use an explicit `report.tarl` policy:

```tarl
policy report_example
when action == "import" and (target == "thirst::collections" or target == "thirst::json") => ALLOW
when action == "write" and target == "stdout" => ALLOW
when true => DENY
```

Run `thirsty run report.thirsty --policy report.tarl`. This policy allows only
the two named imports and console output. It does not require authenticated
identity; select hardened execution and supply verified credentials/signing
configuration when that is required. Collection callbacks retain their active
effect restrictions.

Dictionary entries evaluate in source order. Keys must be hashable guest
values. Repeated keys raise; a literal never silently overwrites an earlier
entry. Keys following Python numeric equality, such as `1` and `true`, collide.
Use explicit subscript assignment or `with_item` when replacement is intended.
Iteration visits insertion-ordered keys. A replacement preserves the original
key and its position, including a Boolean or floating-point key that compares
equal to an integer.

```thirsty
import "thirst::collections" as c
drink scores: Dict[Int, String] = {7: "ready"}
drink labels: Dict[Tuple[Int, String], Int] = {}
labels[c.tuple([7, "read"])] = 3
pour scores[7]
pour labels[c.tuple([7, "read"])]
```

This prints `ready` and `3` on separate lines. The second lookup creates
a fresh tuple with the same contents. Both hosts compare tuple keys by
position, bytes by content and ordered sets by membership. Use `Dict[Any, T]`
for mixed keys or `Dict[Set[Int], T]` for sets of integers. An annotated
dictionary checks existing keys and values together, then enforces both
constraints on later writes through every alias. A Boolean cannot replace
an integer key in a `Dict[Int, T]`, even where the keys compare equal.

```thirsty
import "thirst::collections" as c
enum State { Idle, Busy }
drink work: Dict[State, Int] = {State.Idle: 1, State.Busy: 2}
pour work[State("Idle")]
pour c.unique([State.Busy, State.Idle, State.Busy])
```

This prints `1` and `[State.Busy, State.Idle]`. Both `State("Idle")` and
`State.Idle` select the same member. A different declaration named `State`
has its own members, even if they print the same way. A string such as
`"State.Idle"` is a separate key. Both hosts print nested enum values as
`State.Idle`.

JSON objects, including `json.get` and `json.set` key arguments, require
strings. A dictionary with non-string keys cannot enter the current
governed call context. Convert keys explicitly and handle collisions before
sending that data across either boundary.

```thirsty
enum Status { Pending, Complete }
struct Record { name: String
                status: Status }
drink item = new Record("report", Status.Pending)
item.status = Status.Complete
```

Enum and struct values retain their declaration identity. The runtime
checks struct arity and field types at construction and validates later
field writes. Nested collection annotations apply to function arguments
and returns too. Interface constructors create read-only method
implementations. Structural conformance and polymorphic generic functions remain
planned.

Ordinary `and`/`or` short-circuit and return the selected operand. TARL retains
its stricter eager validation rules for policy expressions. An uncaught language
`throw` is an error with a failing CLI exit; handled `spillage` remains usable.

### Nested values in a struct field

The reference and governed Node hosts keep the element contract on a shared
reservoir when a struct accepts it, including through field replacement.
The existing `Any` alias still points to the same reservoir. In this program
the Boolean write fails before mutation. The integer write succeeds and is
visible through the field. With permission to write stdout the program prints
`rejected` followed by `2`.

~~~thirsty
struct Record { data: Dict[String, Reservoir[Int]] }
drink shared: Any = [1]
drink other: Any = {"items": shared}
drink row = new Record(other)
spillage { push(shared, false) } error { pour "rejected" }
push(shared, 2)
pour row.data["items"][1]
~~~

This guarantee covers supported guest writes. A host that changes its own
Python list directly operates outside the interpreter's write checks.

## Indexing and slicing: M3.1

```thirsty
drink values = [0, 1, 2, 3, 4]
drink last = values[-1]
drink alternating = values[1:5:2]
drink reversed = values[::-1]
values[-1] = 9
```

Indexed reads accept exact native lists, strings, tuples, bytes, and
dictionaries. Sequence indices must be `Int`; `Bool`, floats, and implicit
integer conversions are rejected. Negative indices count from the end.
An out-of-range index raises `IndexError`, including on an empty sequence.
Bytes indexing returns an integer from 0 through 255. String indices count
Unicode code points: combining characters remain separate, and no grapheme
segmentation or normalization occurs.

Dictionary indices retain native hashable-key semantics, including enum and
tuple keys, numeric/boolean key equality, and `KeyError` for missing keys.
Keys are not implicitly converted. Only lists and dictionaries support indexed
assignment. A list assignment replaces an existing element and cannot grow the
list; strings, tuples, and bytes reject assignment.

`value[start:stop:step]` accepts lists, strings, tuples, and bytes. Bounds may be
omitted or `none`; supplied bounds must be `Int`, excluding `Bool`. The stop is
exclusive, negative bounds count from the end, outlying bounds are clipped,
and negative steps traverse backwards. A zero step raises `ValueError`, even
for an empty sequence. Very large integer bounds are clipped without
integer-overflow errors. The result preserves the
container type. A list slice creates a new outer list with shared element
references; it does not deep-copy nested mutable values. Immutable full slices
may reuse the original object.

A read evaluates its receiver, then index, once each. A slice evaluates its
receiver, start, stop, and step once each in that order, then validates the
container and bounds. An exception during evaluation stops later operands;
an invalid value that evaluates normally is checked after the remaining bounds
have evaluated. Indexed assignment preserves the existing order: right-hand
side, receiver, index, then validation and mutation. Slice assignment is
unsupported and is rejected before evaluating its right-hand side or target.
Pure and governed restrictions continue to apply to callbacks in every operand.

Sequence containers must be exact native values, not Python subclasses or
objects providing indexing hooks. Sequence indices and slice bounds do not
invoke host `__index__` conversions. Dictionary keys can still invoke their
Python `__hash__`/`__eq__` methods through trusted embedding; this is a separate
boundary, not a claim that all host callbacks are blocked.

The checker preserves known `Reservoir[T]`, `Tuple[T]`, `String`, and `Bytes`
slice types and checks known index and bound types. Imported tuple and bytes
constructors return static `Any`. An explicit `Tuple[T]` or `Bytes` annotation
checks the value and supplies its static type. Numeric `/`, including
`Int / Int`, has static type `Float`. Mixed `Int`/`Float` arithmetic and
comparison checks accept both operand orders. `and`/`or` unify the possible
operand types instead of assuming a `Bool` result; incompatible alternatives
become `Any`. When an annotated `Reservoir[T]` receives a slice of a source
literal, all source elements are checked conservatively. For example,
`drink values: Reservoir[Int] = [1, "wrong"][:1]` is rejected: the checker
does not execute bounds to prove that the incompatible element is excluded.

M3.1's recorded proof-boundary repair advanced Shadow admission to engine
`0.3.0` and convergence methods `v3`. The current M3.2 repair below supersedes
that engine. Historical verification preserves integrity evidence; it does not
independently replay the stored proof.

## Absolute value and ordered selection

Use `abs` for the magnitude of an `Int`, `Float`, or exact `Decimal`.
Use `min` and `max` with positional arguments to select the least or greatest
value. Both keep the first argument that wins a tie, including its type and
any alias to a collection. A single argument passes through unchanged.

~~~thirsty
drink offset: Int = -17
drink distance: Int = abs(offset)
pour distance
pour min(25, distance, 30)
pour max(0.5, 0.75, 0.25)
pour min(1.0, 1)
~~~

This prints `17`, `17`, `0.75` and `1.0` on separate lines.
A comparison can mix integers and floats. Compare decimals with decimals,
strings with strings, or sequences of the same kind with orderable items.
A list passed on its own stays a list. For example, `min([4, 2])` returns
`[4, 2]`. Comparing scalar Booleans or applying `abs` to one is an error.
These builtins work in functions with an empty effect bound. Printing the
result still requires permission to write to standard output.

### Writing Unicode scalar values

Use an @ immediately before a single or double quote to enter a character
by its Unicode code point. The digits are hexadecimal. This example needs
only permission to write to stdout.

~~~thirsty
drink drop = @"\u{1F4A7}"
drink accent = @'\u{301}'
pour length(drop)
pour length("e" + accent)
pour length(@"\u{E9}")
~~~

Both hosts print 1, 2 and 1. The last two strings have different code
points even when they look alike. The lexer does not normalize them.
A doubled backslash keeps the following escape literal. For example,
`@"\\u{41}"` produces six characters, beginning with a backslash.
Keep ordinary quotes when you want existing string escape behavior.

### Comparing strings

Strings compare by Unicode code point, from left to right. The first
difference determines the order. An exact prefix sorts before a longer
string. Comparisons preserve spelling, case and combining marks.

~~~thirsty
drink stem = "café"
pour stem < stem + "s"
pour stem == "cafe"
pour min("delta", "alpha")
~~~

The program prints `True`, `False` and `alpha`. Direct string comparisons,
including those made by `min` and `max`, spend steps only on the portion
examined. A long common prefix can exhaust the
[execution budget](EXECUTION_CONTROL.md#sequence-result-limits).

### Comparing nested sequences

Compare two lists, two tuples or two byte sequences from left to right.
The first unequal pair decides the order. When the shared portion is
equal, the shorter sequence sorts first. Nested pairs follow the same rule.

~~~thirsty
drink early = [[1, 4], [2]]
drink late = [[1, 4], [3]]
pour early < late
pour min(late, early)
pour [1, 2] == [1, 2, 3]
~~~

This prints `True`, `[[1, 4], [2]]` and `False`. Only visited pairs consume
comparison steps. Text within a pair also uses the string scan allowance.
Comparing a sequence to itself succeeds without descent. Distinct cyclic
sequences can reach the nesting limit. That error is recoverable, while
exhausting the host step budget stops the entire run.

## Boolean and type coherence (M3.2)

Scalar Boolean values no longer act as numbers in language operators.
Arithmetic, ordering, and arithmetic negation with a `Bool` raise a type error.
Native integer arithmetic on both hosts follows the operator's
[integer magnitude ceiling](EXECUTION_CONTROL.md#integer-arithmetic-limits).
`Bool == Bool` and `Bool != Bool` are valid; equality or inequality between a
Bool and another present type is rejected, including `true == 1`. Equality
and inequality against `none` test presence for every type, including Bool.
Known invalid operands are diagnosed by the checker. Runtime checks cover values whose static type is
`Any`. Ordinary `and`/`or` retain short-circuit operand selection, and `not`
retains its existing truthiness behavior.

This scalar contract does not recursively change container equality or
dictionary hashing/equality. Native nested values keep their prior comparisons;
dictionary keys such as `true` and `1` still collide. A known `Dict[Int, T]`
annotation rejects a Boolean index statically, while `Dict[Any, T]` keeps the
dynamic native-key behavior.

```thirsty
enum State { Queued, Done }
struct Row { state: State }
drink groups: Dict[string, Reservoir[Row]] = {"pending": [new Row(State.Queued)]}
drink first: Row = groups["pending"][0]
first.state
```

Nested generic annotations preserve declared enum and struct types. The checker
uses per-declaration identity, so separate declarations with the same name and
fields are distinct types. It prepares nominal descriptors before top-level
function signatures, including recursive struct placeholders. Each full function
signature resolves in its declaration scope before parameter value bindings can
shadow type names. Runtime declarations still execute in source order. Lowercase
primitive aliases work inside nested annotations. An explicitly shadowing nominal
declaration resolves in its lexical scope, including existing runtime struct-field
checks.

All existing generic descriptors check their constructor, argument count, and
each argument during assignability and unification. This includes `Task`,
`Result`, `Governed`, and custom generic descriptors. Malformed annotations and
excess arguments report errors instead of discarding information. At M3.2,
unknown leaf names retained static `Any` fallback. The current checker reports
unresolved annotation names. Omitted arguments retain compatibility
defaults, such as `Result[Int]` resolving to `Result[Int, Any]`. This does not
add runtime implementations for previously unsupported generic forms.

Known dictionary index types are checked against the declared key type on both
reads and writes. `Any` remains dynamic. An annotation is also retained
statically when its declaration has no initializer. At M3.2, this retained
type supplied no definite-assignment guarantee or general runtime enforcement
of variable and function annotations. The current checker requires definite
assignment for delayed typed bindings. Structure field checks and shared
collection contracts are described in later sections.

Malformed struct/interface members now produce a progressing parser diagnostic
instead of repeating on the same token. Standalone cascade statements check
their operands and arguments. The accompanying Shadow correction prevents a
symbolic proof from equating Boolean `true` with integer `1` and advances the admission engine
to `0.4.0`, with `alpha-renamed-ast-equivalence/v4` and
`z3-symbolic-equivalence/v4`. Engines `0.1.0`, `0.2.0`, and `0.3.0` require
explicit historical integrity verification; current assurance requires
reanalysis.

The development plan tracks follow-ups for mutation through annotated aliases. The next increment below addresses
known callable signatures and loop element inference. Broader M3 tooling and
robotics remain open and deferred respectively.

## Reusable type aliases

Use `type Name = ExistingType` to introduce a module-local name for an
annotation. Add parameters in brackets when callers supply some of the types.

```thirsty
type Count = Int
type Rows[T] = Reservoir[T]
type Inventory[T] = Dict[String, Rows[T]]

glass first(items: Inventory[Count]) -> Count {
    return items["stock"][0]
}
pour first({"stock": [12, 21]})
```

Declare aliases at module scope before using them in annotations. An alias
can refer to built-in types, its own parameters, and earlier alias, enum,
struct, or interface declarations in its module. Free names in the alias
target resolve where the alias is declared. Actual type arguments resolve
where the alias is used. A parameterized alias requires every argument.
The checker diagnoses recursive or forward alias dependencies, duplicate
parameters, and expansions that exceed the size or depth limit.

Aliases share the identity of their target types. They work in annotations
for bindings, functions, record fields, and nested type arguments. A type
alias is private to its module. A value may use the same spelling and is
looked up separately. Functions in a source dependency can expose signatures
with alias annotations through their ordinary exports.

The reference host and policy-bound Node enforce the expanded annotation
at the same boundaries as the equivalent direct type. A collection stored
through an alias retains its mutation checks after passing through `Any`.
The available runtime types depend on the target, including the Node
dictionary contract's `String` key requirement. Type parameters introduced
here belong to aliases. Standalone JavaScript and LLVM reject alias declarations.

## Callable consistency and iteration (M3.4)

The checker retains the possible signatures when a value is selected from known
functions, including a collection of functions. Internally, `FunctionUnionType`
represents one selected callable with several possible signatures. Calls must
satisfy the argument count and parameter types of every alternative; the checker
joins their return types. This does not perform overload dispatch or choose a
different function based on argument types.

```thirsty
glass increment(value: Int) -> Int { return value + 1 }
glass half(value: Float) -> Float { return value / 2 }

drink operations = [increment, half]
drink mut total: Float = 0.0
refill (operation in operations) {
    total = total + operation(4)
}
total
```

This computation returns `7.0` without a policy. The loop retains both known
signatures; `4` is valid for each, and the call's static result is `Float`.
Changing the argument to `4.5` is a static error because `increment` requires
`Int`. Selecting `operations[0]` still retains the collection's possible
signatures; constant-index narrowing is not implemented.

Callable common-type joins flatten existing alternatives and deduplicate only
exact descriptors, including nominal declaration identity and nested arguments.
`Any` parameters and broader/narrower signatures are not considered exact
duplicates. Different arities remain visible and an invocation that cannot
satisfy every alternative reports E030. Parameter incompatibility reports E021.
Callable assignment uses contravariant parameters and covariant returns: a
replacement must accept the inputs promised by the destination and return a
compatible result. For example, accepting `Float` can replace accepting `Int`
under numeric widening, provided the result contract also fits; the reverse
would accept calls the replacement cannot support.

For a known callable on the right, `value | function` and `value -> function`
check one argument and retain the joined result type. Existing noncallable
fallback behavior remains: `|` returns its left value and `->` returns its
right value after evaluating both operands. An unknown callable remains dynamic.

M3.4 initially checked direct nominal constructor names and kept ambiguous
constructor aliases and Task/cascade operands gradual. The M3.5 rules below
replace those constructor and awaited-result limitations with explicit types.

The descriptor API compares `TypeVariable` names. Equal names match. Different
names are incompatible for assignment and their join preserves both descriptors
in `ValueChoice`. Quantified generic functions remain separate work.

### Choosing a pipeline stage

A collection can contain a function and an ordinary value. A read with a
variable index or a loop binding retains both possibilities. Calling the read
directly produces E031 when a known alternative cannot be called. A type test
can rule out that alternative for an immutable local binding.

~~~thirsty
glass triple(n: Int) -> Int { return n * 3 }
drink stages = [triple, "text"]
for selected in stages {
    drink piped: Int = 4 |> selected
    pour piped
    pour 4 -> selected
    thirsty (selected is String) {
        pour selected + "!"
    } hydrated {
        pour selected(4)
    }
}
~~~

The function iteration prints `12` three times. The string iteration prints
`4`, `text` and `text!`. With a noncallable stage, `|` and `|>` keep the
input and `->` selects the stage itself. The first result can be assigned to
`Int`. The arrow result can be either `Int` or `String`.

Every possible callable must accept the input. A wrong argument type produces
E021. A wrong number of arguments produces E030. Its message uses a name or
an expression category. It omits the function body and subscript keys. The
CLI can still display the source line at the error location.

An explicit `Any` can defer a callability check to the host. Both hosts fail
at the call if the actual value is a string. A mutable binding can change after
a guard, so the checker keeps its alternatives.

### Source callable annotations

`Callable[Int, String, Bool]` accepts two positional arguments, `Int` and
`String`, and returns `Bool`. The final type argument always describes the result.
`Callable[Bool]` accepts zero arguments. Calls through a `Callable` annotation use
the stated positional arity even when the bound function declares defaults.

```thirsty
glass apply(operation: Callable[Int, Int], value: Int) -> Int {
    return operation(value)
}
glass double(value: Int) -> Int { return value * 2 }
drink operations: Reservoir[Callable[Int, Int]] = [double]
pour apply(operations[0], 21)
```

The reference and governed Node hosts verify the declaration when binding a
callable, including through `Any`, and when writing to an annotated collection.
The function must accept all the argument types promised by the annotation and
declare a compatible result. An omitted result declaration counts as `Any` at
runtime. Use an explicit result declaration when the caller requires a concrete
type, including on lambdas. Untyped inputs accept any value. An annotation may
contain other callable annotations, typed containers, or nominal types.

On both hosts, a bound fountain method's signature starts with the first
explicit argument after the receiver. A fountain constructor with at most one
initializer has result type `Any` in a callable annotation.

The binding preserves the original function and its defining scope. Policy,
authority, and effect bounds still apply on invocation. `Callable` describes
types and arity. Intrinsics and host-injected callables without guest signature
metadata require a typed Thirsty-Lang adapter. Proof context remains subject to
the TARL value model.

### Interface contracts

An interface defines a named contract for a set of methods. Supply compatible
Thirsty-Lang callables to construct a read-only implementation. Two different
interface declarations have distinct types even if all their signatures match.

```thirsty
interface Scaler {
    scale(value: Int) -> Int
}
glass double(number: Int) -> Int { return number * 2 }
drink scaler: Scaler = Scaler(scale: double)
pour scaler.scale(value: 42)
```

Construction checks every supplied signature before creating the implementation.
An implementation can accept broader inputs or return a narrower type. Each
method exposes the argument names declared in the interface. Both hosts check
the method's actual arguments and result, including when a call arrives through
`Any`. An omitted annotation is `Any`. Method tables cannot be reassigned,
including through aliases.

The original callable's authority and effect bounds still apply. The method
also retains the execution restrictions of its construction and caller.
Interface implementations carry executable methods and are outside the TARL
data context. Send ordinary data to a governed decision and use an interface
method to process the result within its permitted effects.

Both hosts can import an interface's constructor and invoke its methods.
`thirsty check` and the governed Node builder resolve imported nominal types
through immutable local aliases.

### Runtime arity

Runtime calls must supply the required parameters of functions, lambdas, morphs,
governed functions, bound fountain methods and fountain constructors. Missing
required or excess arguments raise `TypeError` before binding, body execution,
contract predicates, or function-policy evaluation. Caller expressions still
evaluate once in their existing order before entering the callable; an arity
error does not undo argument effects. Fountain initialization checks the explicit
argument count before field defaults, excludes a leading `self` receiver, and
requires zero arguments when no initializer exists. The implicit `this` receiver
continues to work. Struct construction retains its exact field-count check.
Named arguments bind to the corresponding declared parameters. Omitted optional
arguments use their defaults. Foreign Python signatures depend on host metadata.

M3.5 also rejects duplicate parameter names: the checker reports E010 for
functions, lambdas, morphs, and methods; runtime binders raise `TypeError`
before binding, contracts, or bodies, and initializers before field defaults.
This prevents a duplicate `self` from making policy and body use different
receivers. Source methods support leading `self` or implicit `this`; leading
`this` is accepted only in host-created ASTs, since it is a reserved source
keyword. A remaining `this` parameter conflicts with the bound receiver and
reports E901 in method AST checking, with runtime rejection as well. A
nonleading `self` is still an ordinary parameter; the actual receiver remains
separately bound and included as `this`. Caller argument effects are not undone.

For `refill (item in iterable)`, the checker resolves `iterable` in the enclosing
scope before introducing `item`. A `Reservoir[T]`, `Tuple[T]` or `Set[T]`
yields values of type `T`. A `Dict[K, V]` yields keys of type `K`. A string
yields `String` elements. Nested and same-named nominal declarations retain
their identity.
The loop binding is immutable and local to each iteration. Unknown iterable or
element types remain dynamic. A known noniterable reports E025 at its expression;
an unresolved name keeps its original diagnostic without an extra E025.

Runtime iteration evaluates the source once and uses its native iterator
protocol without materializing it first. Lists, dictionary keys, strings,
tuples, sets, bytes, generators and valid host `__getitem__` sequence objects
follow that protocol. Invalid dynamic values raise `TypeError` before the
loop body runs. Iteration order, per-iteration closure scope, early returns,
thrown values, iterator exceptions, cascades, and governance denials retain
their execution behavior. Ordinary errors remain catchable by `spillage`;
governance denials propagate.

Host-provided iterators remain trusted Python inputs, including code inside
`__iter__`, `__next__`, or `__getitem__`. This increment adds neither guest
generator syntax nor iteration budgets. M4.1 subsequently adds shared cooperative
step/deadline/call limits and cancellation; global memory/output accounting,
host-iterator preemption, and hostile-host isolation remain open.

## Value identity (M3.5)

Struct and enum constructor values now have an internal `ConstructorType`,
distinct from the nominal instance descriptor. The distinction survives aliases,
collection selections, and known callable choices. Nominal annotations denote
instances, including annotations resolved through a known constructor alias:

```thirsty
struct Row { value: Int }
drink build = Row
drink row: build = new build(7)
drink answer: Int = row.value
answer
```

The alias keeps the field signature and constructed `Row` identity. A constructor
value cannot satisfy an instance annotation. Calling a known instance, or using
it as `new value(...)`, reports E031; a dynamic noncallable raises `TypeError`.
Struct fields require an instance, while enum variants are accessed through
their constructor, including an alias. Enum construction takes one argument;
valid variant strings or members are checked at runtime.

Known ordinary calls, `new`, `|`/`|>`, and `->` check the same signatures.
`FunctionUnionType` may retain function and constructor alternatives; every
alternative must accept the argument count and types, and returns are joined.
This remains one selected callable, without overload dispatch. Instance pipe
fallbacks remain unchanged. A [mixed pipeline stage](#choosing-a-pipeline-stage)
retains the result of each possible path. Explicit `Any` and unknown foreign
values can still defer checks to the host.

The type of `cascade expression` is now the expression's awaited result. For
example, cascading a known `Int`-returning function yields `Int`; a known
returned callable retains its signature for later calls and pipes. Nested
collections, assignments, and return checks use that result directly. Declaring
such an `Int` result as `Task[Int]` is a mismatch. Cascade propagates
errors and governance restrictions. A dynamic call to a noncallable value
fails after evaluating its callee and arguments once.

DNS and HTTPS return opaque task handles. The checker rejects calling
a known task with `E031` and reading or assigning one of its members
with `E901`. This includes `Task[Any]`, which leaves the result type open
while still requiring a task. Use [shared task operations](#shared-task-operations)
to observe or join a handle under the applicable authority.

For a task on the right of a pipeline, `7 | pending` keeps the integer
and `7 -> pending` selects the same task. Both expressions evaluate both
operands. Neither joins or consumes the task. An explicit `Any` binding
can defer a check until execution.

### Governed native values and live snapshots

Governed function and contract-bearing method contexts can contain registered
native structs, fountains, and enum members, including nested fields and results.
The bounded projector copies exact JSON values and emits native envelopes under
`thirsty.native-value.v1`. Each native value carries runtime scope/declaration
tokens plus declared fields or an enum variant. Existing JSON parameter paths
remain unchanged; native fields use paths such as `row.fields.value`.
The detailed [governed value context contract](GOVERNED_VALUE_CONTEXT.md) defines
the layouts, registration, policy paths, proof boundary, and outstanding work.

Both explicit `self` and implicit `this` receivers enter the context. Exit adds
the actual returned value as `result` and validates it even without an explicit
exit predicate. A governed/contract-bearing parameter named `result` denies
before entry callbacks or the body to prevent an exit-binding collision.
Ordinary uncontracted parameters and nested fields named `result` remain valid.

One entry snapshot is compared with the live values after callback-capable
checks and before execution. Exit captures a new snapshot after the body, so
intentional body mutation is allowed; mutation during exit checks denies the
return. Each active policy must admit the same call values. A positive proof's
`original_context_hash` must match the composed context captured before policy
evaluation. Registered-source enrichment keeps its separate evaluated-context
checks. Exit projection and contracts do not introduce a TARL exit-policy gate.

Projection rejects cycles, forged `__thirsty_native__` key segments, invalid
native layouts, unsupported foreign values, and exceeded limits without calling
their conversion or traversal hooks. Limits are depth 32, 10,000 nodes,
1,048,576 aggregate UTF-8 string/key bytes, 1,048,576 aggregate binary bytes,
and 4,096-bit integer magnitude.
Generated metadata and repeated alias expansions count toward the budgets;
the byte limit is not a complete encoded-JSON or whole-runtime memory limit.

On both hosts, a governed predicate that reorders dictionary keys or splits
one shared reservoir into two equal copies prevents the handoff. A fresh
equal collection may replace another if the key order and sharing pattern
within the snapshot stay the same. These checks cannot detect changes
restored between checkpoints or guarantee atomic traversal.
Native tokens are local identity, not portable source provenance. External
native adapters, composite call receipts, closure provenance, a full policy
namespace, ownership controls, and global execution budgets remain open. Exit
denial cannot undo earlier body effects. The Python embedding host remains
trusted; neither OS sandboxing nor whole-program verification is claimed.
M3-M7 remain incomplete and robotics stays deferred. Consult the separate
[M3.5 verification record](operations/M3_VALUE_IDENTITY_VERIFICATION.md) for the
increment's integration outcome; earlier totals do not verify it.

### Portable governed function contracts

The reference and governed Node hosts enforce `requires`, `ensures` and
`invariant` on named functions. Entry binds positional, named and default
arguments, validates their declared types, and captures a bounded snapshot.
The host checks the precondition and entry invariant before sending the
function action, projected arguments and host authority to TARL. A successful
decision binds the exact composed context to its proof. Declared effect bounds
still apply inside predicates and the body.

After a successful body and its finalizers, the host validates the return
type and binds the actual value as `result`. The postcondition and exit
invariant run against that new snapshot. A failed predicate, invalid
projection or changed snapshot is a terminal governance denial. Already
completed body effects remain visible after exit denial.

Save the following program as `reserve.thirsty`.

```thirsty
module reserve: governed
glass reserve(units: Int, approved: Bool) -> Int effects []
    requires units > 0 ensures result == units invariant units <= 40 {
    return units
}
pour reserve(12, true)
```

Save this policy as `reserve.tarl`.

```tarl
when action == "reserve" and IS_TRUE(approved) and VALUE_OR(units, 41) <= 40 => ALLOW
when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW
when true => DENY
```

Save this explicit schema as `reserve.json`.

```json
{
  "fields": [
    {"name": "action", "kinds": ["string"]},
    {"name": "approved", "kinds": ["bool"], "required": false},
    {"name": "target", "kinds": ["string"], "required": false},
    {"name": "units", "kinds": ["int"], "required": false}
  ]
}
```

```text
thirsty run reserve.thirsty --policy reserve.tarl --context-schema reserve.json --authority operator
thirsty build reserve.thirsty --policy reserve.tarl --context-schema reserve.json
thirsty run-js reserve.js --policy reserve.tarl --context-schema reserve.json --authority operator
```

Both launchers print `12`. Node binds the canonical schema in the built
artifact and rechecks it at launch. Field order and JSON whitespace can
change. A different schema or an omitted schema fails artifact verification.
The verified host pins the same fingerprint for every broker request.
Use an operator-owned archive outside the Node launch directory with
`--audit-db` and `--require-audit` to persist both decisions. Their proofs
carry the active context schema fingerprint.

Node accepts TARL paths rooted at declared function parameters, including
native record paths such as `row.fields.amount`. `VALUE_OR(path, fallback)`
uses an explicit scalar literal only when a field is absent. Present values
must match the fallback's Boolean, string, or numeric kind. Malformed paths,
conflicting representations, nulls, and wrong kinds fail closed. A field used
only through `VALUE_OR` or `IS_TRUE` is optional in the derived schema. Direct
references keep the required-field contract. TARL still validates both sides
of Boolean operators.

In this policy, each fallback is outside the granting condition, so an absent
field cannot satisfy that rule. The explicit schema further limits `units` to
Int. The default build derives a schema if the host supplies neither schema
argument. Ordinary Node uses a single static policy and a host-asserted
subject. Registered sources and fountain method contracts require the
reference host.

### Tuple data in governed calls

Both hosts project a tuple into an object with a native `tuple` marker and an
ordered `items` array. A TARL policy can require the marker and inspect the
members. The archived entry hash commits to their order and projected values.
Nested members use the same rules as ordinary arguments, including SHA-256
for `Bytes` and live snapshot rechecks for mutable lists or dictionaries.

Save this program as `review.thirsty`.

~~~thirsty
import "thirst::collections" as collections

glass review(batch: Tuple[Int]) -> Tuple[Int] effects []
    requires batch[0] == 7 ensures result[0] == 8 {
    return batch[::-1]
}
drink reviewed = review(collections.tuple([7, 8]))
pour reviewed[0]
~~~

Save this policy as `review.tarl`.

~~~tarl
when action == "import" and VALUE_OR(target, "") == "thirst::collections" => ALLOW
when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW
when action == "review" and VALUE_OR(batch.__thirsty_native__.kind, "") == "tuple" and LEN(batch.items) == 2 => ALLOW
when true => DENY
~~~

Save the policy's field types as `review.schema.json`. The tuple fields are
optional because import and stdout requests do not carry call arguments.

~~~json
{
  "fields": [
    {"name": "action", "kinds": ["string"]},
    {"name": "target", "kinds": ["string"], "required": false},
    {"name": "batch.__thirsty_native__.kind", "kinds": ["string"], "required": false},
    {"name": "batch.items", "kinds": ["list"], "required": false}
  ]
}
~~~

~~~text
thirsty run review.thirsty --policy review.tarl --context-schema review.schema.json --authority reviewer
thirsty build review.thirsty --policy review.tarl --context-schema review.schema.json
thirsty run-js review.js --policy review.tarl --context-schema review.schema.json --authority reviewer
~~~

Both runs print `8`. Tuple and Reservoir remain distinct in the policy context
even when their members are identical. Older verified Node artifacts keep the
governed value support from their original compiler. Rebuild such an artifact
to admit tuples in governed calls.

### Binary data in governed calls

Both hosts can inspect immutable `Bytes` at governed call boundaries. A
binary value is projected as its exact `byte_length` and lowercase `sha256`
digest under the reserved native kind `bytes`. TARL receives those fields
and the native marker. The program still receives the original immutable data.
A rule can bind admission to a digest the operator obtained through a trusted
process. A digest can reveal equality across observations and can be checked
against likely payloads. Treat the digest as sensitive metadata when the
underlying data is sensitive.

The 1 MiB binary budget applies separately to each snapshot. Repeated
references count toward the limit. Exit snapshots count the arguments and
the result together. Replacing a byte value with different same-length data
between live checks denies the call. Rebuild an earlier Node artifact to use
binary projection. Earlier artifacts whose bytes match the prior compiler
output retain their original behavior.

Save this program as `inspect-packet.thirsty`.

~~~thirsty
import "thirst::fs" as fs

glass inspect_packet(packet: Bytes) -> Int effects []
    requires packet[0] == 0 {
    return packet[1]
}

pour inspect_packet(fs.read_bytes("packet.bin"))
~~~

Create the four-byte test packet in the same directory.

~~~python
from pathlib import Path

Path("packet.bin").write_bytes(bytes([0, 255, 13, 10]))
~~~

Save this policy as `inspect-packet.tarl`.

~~~tarl
when action == "import" and VALUE_OR(target, "") == "thirst::fs" => ALLOW
when action == "read" and VALUE_OR(target, "") == "thirst::fs.read_bytes:packet.bin" => ALLOW
when action == "inspect_packet" and VALUE_OR(packet.__thirsty_native__.kind, "") == "bytes" and VALUE_OR(packet.byte_length, 0) == 4 and VALUE_OR(packet.sha256, "") == "e9489f37fb3051e9efa1dc916004d7274e7b63975e3209708947267f2393a9be" => ALLOW
when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW
when true => DENY
~~~

~~~text
thirsty run inspect-packet.thirsty --policy inspect-packet.tarl --authority reviewer
thirsty build inspect-packet.thirsty --policy inspect-packet.tarl
thirsty run-js inspect-packet.js --policy inspect-packet.tarl --authority reviewer
~~~

Both hosts print `255`. Changing the last byte preserves the length and
denies the call under the digest rule. Removing the file-read grant denies
access before the call. Both denials produce an empty stdout stream.

### Verify archived binary admission offline

An operator can check which binary arguments a recorded TARL decision covered.
For the packet example, capture an audit archive and retain its head in
trusted storage before handing off the archive. Node requires the archive
outside the guest's launch directory.

~~~text
thirsty run inspect-packet.thirsty --policy inspect-packet.tarl --authority reviewer --audit-db ../packet-audit.sqlite3 --require-audit
tarl audit checkpoint --db ../packet-audit.sqlite3 --out ../packet-audit.head
tarl audit query --db ../packet-audit.sqlite3 --verdict ALLOW --json
~~~

Take `RUN_ID` from `launch_binding.run_id` in the recorded decision. Save the
expected call as `packet-call.json`. The null placeholder will be replaced
with the file's bytes during verification.

~~~json
{
  "action": "inspect_packet",
  "authority": {"subject": "reviewer", "authenticated": false, "grants": []},
  "arguments": {"packet": null}
}
~~~

~~~text
thirsty verify-binary-admission --audit-db ../packet-audit.sqlite3 --checkpoint ../packet-audit.head --run-id RUN_ID --policy inspect-packet.tarl --call packet-call.json --binary /packet packet.bin
~~~

Each repeatable `--binary` option selects an existing null argument slot using
JSON Pointer. For an argument containing a list, `/batch/frames/0` identifies
its first frame. Ordinary JSON arguments are supplied with their original
values. The verifier reconstructs the original context from the files and
the authority fields. It checks the exact policy and historical `ALLOW` in
one read-only view of the archive through the trusted checkpoint. An appended
record stays outside an earlier checkpoint. The report includes the proof's
archive link hash, original context hash, and launch binding.

An ordinary unsigned host proof relies on the trust of the independently
retained checkpoint. For an archived Ed25519 signature, supply its public
proof-signer file with `--ed25519-key-file`. Successful verification concerns
admission at the archived evaluation time. File transfer and external output
completion require their own receipts. Supplying changed bytes or a different
call, policy, or launch returns a failure status.

### Verify binary members of archived tuples

A call manifest can declare `tuple_paths` alongside `arguments`. Each entry
is a distinct JSON Pointer, relative to `arguments`, that selects an existing
array. The verifier fills the null slots from `--binary` files and then
constructs the tuples from the deepest path upward. Array positions and
unlisted arrays retain their original meaning. The verifier constructs native
metadata using the same projector as live calls.

Save this guest as `inspect-bundle.thirsty`.

~~~thirsty
import "thirst::collections" as collections
import "thirst::fs" as fs

glass inspect_bundle(bundle: Tuple[Tuple[Bytes]]) -> Int effects []
    requires bundle[0][0][0] == 0 {
    return bundle[0][0][1]
}

drink payload = fs.read_bytes("packet.bin")
drink inner = collections.tuple([payload])
pour inspect_bundle(collections.tuple([inner]))
~~~

Save the policy as `inspect-bundle.tarl`.

~~~tarl
when action == "import" and VALUE_OR(target, "") in ["thirst::collections", "thirst::fs"] => ALLOW
when action == "read" and VALUE_OR(target, "") == "thirst::fs.read_bytes:packet.bin" => ALLOW
when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW
when action == "inspect_bundle" and VALUE_OR(bundle.__thirsty_native__.kind, "") == "tuple" => ALLOW
when true => DENY
~~~

Create `packet.bin` in the guest's launch directory.

~~~python
from pathlib import Path

Path("packet.bin").write_bytes(bytes([0, 255, 13, 10]))
~~~

Save this manifest as `bundle-call.json`. The binary pointer `/bundle/0/0`
uses the original argument structure. It does not include the projected
marker or `items` keys.

~~~json
{
  "action": "inspect_bundle",
  "authority": {"subject": "reviewer", "authenticated": false, "grants": []},
  "arguments": {"bundle": [[null]]},
  "tuple_paths": ["/bundle", "/bundle/0"]
}
~~~

~~~text
thirsty run inspect-bundle.thirsty --policy inspect-bundle.tarl --authority reviewer --audit-db ../bundle.sqlite3 --require-audit
tarl audit checkpoint --db ../bundle.sqlite3 --out ../bundle.head
tarl audit query --db ../bundle.sqlite3 --verdict ALLOW --json
thirsty verify-binary-admission --audit-db ../bundle.sqlite3 --checkpoint ../bundle.head --run-id RUN_ID --policy inspect-bundle.tarl --call bundle-call.json --binary /bundle/0/0 packet.bin
~~~

The guest prints `255`. Use the `launch_binding.run_id` from the
`inspect_bundle` decision. To capture a Node archive, build with
`thirsty build inspect-bundle.thirsty --policy inspect-bundle.tarl` and run
`thirsty run-js inspect-bundle.js` with the same policy, authority, and
audit options and a separate archive path. Omitting either tuple declaration
or changing the bytes makes the context differ from the captured decision.

### Authenticate an audit checkpoint at handoff

Use a dedicated `audit-checkpoint` key to sign a verified proof archive
head. The signature covers the archive identifier, head hash, and number
of records. Keep the private key with the archive operator. Give the verifier
the public key and expected archive identifier through an independently
trusted channel.

~~~text
tarl keygen audit-checkpoint --key-id packet-officer --out checkpoint.key --pub checkpoint.pub
tarl audit checkpoint --db ../packet-audit.sqlite3 --sign-with checkpoint.key --archive-id packet-review --out ../packet-audit.json
tarl audit verify-chain --db ../packet-audit.sqlite3 --checkpoint ../packet-audit.json --checkpoint-key checkpoint.pub --archive-id packet-review
~~~

Add `--checkpoint-key checkpoint.pub --archive-id packet-review` to
`thirsty verify-binary-admission` and use the signed JSON for `--checkpoint`.
The binary verifier checks the signed prefix even after later appends.
`tarl audit verify-chain` compares the full current archive with the signed
checkpoint. Keep a separately trusted latest checkpoint when freshness
matters. The signer must have a valid chain and writes signed output to a
new file when `--out` is used.

## Collection library

Import with `import "thirst::collections" as c`. Arguments are positional.

| API | Behavior |
|---|---|
| `map(fn, values)`, `filter(fn, values)` | Return new lists; callbacks execute in the caller's effect context |
| `reduce(fn, values[, initial])` | Fold values; omitting initial on empty input is an error |
| `sort(values[, reverse[, key]])` | New sorted list; reverse must be Bool |
| `unique(values)`, `flatten(values)`, `zip(a, b, ...)` | Ordered uniqueness, recursive list/tuple flattening, shortest-input zip |
| `dict(pairs)` | Construct from two-element key/value pairs; duplicate keys error |
| `keys(d)`, `values(d)`, `items(d)` | Dictionary inspection in insertion order |
| `has(collection, key)` | Whether a dictionary contains the key or an ordered set contains the member |
| `with_item(d, key, value)` | Shallow dictionary copy with an explicit replacement |
| `merge(a, b[, overwrite])` | Shallow merge; duplicate keys error unless overwrite is true |
| `tuple(values)`, `bytes(values)` | Immutable sequence / byte representation; bytes require integer 0-255 |
| `encode_utf8(text)`, `decode_utf8(data)` | Explicit strict UTF-8 conversion; malformed byte sequences error |
| `set(values)` | Immutable ordered set of hashable guest values |
| `set_union(a,b)`, `set_intersection(a,b)`, `set_difference(a,b)` | New ordered sets; both inputs must be set values |
| `to_list(values)` | Explicit list conversion |
| `kind(value)` | Tag: none, bool, int, float, string, list, dict, tuple, bytes, set, function, or object |
| `group_by(fn, values)` | Ordered dictionary of lists keyed by a callback result |
| `sum(values)` | Sum finite Int/Float values; bool and non-finite results are rejected |

### Standard module dictionaries

An import binds a new dictionary. For example, `keys` on `thirst::tasks`
returns `join`, `ready`, `cancel`, `wait_any` and `wait_all` in that order
on both hosts. The matching entries of `values` and `items` refer to the
same functions. Looking one up through a copy preserves its permission
checks. Use names when selecting operations across hosts. A member
available only on the reference host can shift later positions.

The [module inventory](THIRSTY_LANG_UTF_101.md#81-imports) lists the
shared modules and the reference-only members. For file writes, use
`write_file_atomic` or `write_bytes_atomic` with a permitted target.
Rebuild ordinary governed JavaScript and renew any artifact signatures
after upgrading from the earlier Node export order.

### Collection limits

Tuple, bytes, and ordered-set construction prevents structural mutation of that
container. Copying is shallow: a tuple can still refer to a mutable list.
Native dictionaries have a [1,000,000-key ceiling](EXECUTION_CONTROL.md#dictionary-capacity).
Replacing a key at capacity preserves its position. Adding another key
raises a recoverable error. Use comprehensions to build lists and dictionaries.
A generator declared with `glass*` produces values on demand with `yield`.

### Collection sums

~~~thirsty
import "thirst::collections" as c
drink payments = [9, 5, -2]
pour c.sum(payments)
pour c.sum(c.tuple([1, 2.5]))
~~~

The program prints `12` and `3.5`. Integer inputs preserve an exact
integer sum. An empty input gives integer zero. The first float changes
the running total to floating point, so input order can affect rounding.
Use the decimal module for exact decimal sums.

Each addition respects the [integer limit](EXECUTION_CONTROL.md#integer-arithmetic-limits).
With a four-bit limit, `c.sum([9, 7, -1])` stops at 16 before reaching
the last item. The final value alone cannot establish that a sum fits.

### Collection transforms

~~~thirsty
import "thirst::collections" as c
drink samples = [1, 2, 3]
glass doubled(n) { return n * 2 }
glass even(n) { return n % 2 == 0 }
glass add(a, b) { return a + b }
pour c.map(doubled, samples)
pour c.filter(even, samples)
pour c.reduce(add, samples, 0)
~~~

The three results are `[2, 4, 6]`, `[2]` and `6`. To keep all the
original items in groups, use `c.group_by(even, samples)`. The first
group contains 1 and 3 and the second contains 2.

Each call takes a shallow snapshot before the first callback. Appending,
replacing or removing entries in the input cannot change the remaining
visits. Nested objects stay shared. The callback still runs under the
caller's policy and authority. A failed callback ends the traversal.

The [result allowance](EXECUTION_CONTROL.md#total-sequence-results-in-one-run)
must fit the entire output of `map` or all the grouped items of `group_by`
before the first call. Filtering spends a slot after a predicate accepts
an item. An effect in that predicate can therefore precede a limit stop.
Use a pure predicate when earlier output would be undesirable.

### Stable sorting

Use the second argument to choose descending order and the third to
select a key. Rows with the same rank keep their original order.

~~~thirsty
import "thirst::collections" as c
drink scores = [[2, 7], [1, 4], [2, 9]]
glass rank(row) { return row[0] }
pour c.sort(scores, true, rank)
pour scores
~~~

The first line is `[[2, 7], [2, 9], [1, 4]]`. The second shows the
original input. Sorting takes a shallow snapshot, then calls the key
once per item in input order. Appending to the original list from a
key function cannot add work to this sort. The elements themselves
remain shared. A [result limit](EXECUTION_CONTROL.md#total-sequence-results-in-one-run)
that cannot fit the list stops the run before any key effects.

### Typed ordered sets

```thirsty
import "thirst::collections" as c
enum Role { Reader, Editor }
drink team: Set[Role] = c.set([Role.Editor, Role.Reader, Role.Editor])
drink labels: Dict[Set[Role], String] = {team: "staff"}
for role in team { pour role }
pour labels[c.set([Role.Reader, Role.Editor])]
```

The loop prints `Role.Editor` and `Role.Reader` in first occurrence order.
The lookup prints `staff` because both sets have the same members. Indexing
or slicing a set is invalid. Use `c.to_list(team)` for a positional copy.
Use `c.set_union`, `c.set_intersection` and `c.set_difference` for set algebra.

A `Set[T]` annotation checks the set and every retained member. The bare
form `Set` accepts any ordered set. The collection functions return dynamic
values, so use an annotation to give loop variables and comprehensions a
known type. A list, tuple or dictionary fails the set check even if its
contents match. Both hosts enforce member types through aliases of an
enclosing dictionary or reservoir. The checker rejects mutable member types
such as `Set[Reservoir[Int]]`, including through generic type aliases.
Like `Tuple`, `Set` is now a built-in type name. If an older program used
that name for a type alias or alias parameter, choose a different name.

Numeric duplicates keep the first representative. The expression
`c.set([true, 1])` satisfies `Set[Bool]` and fails `Set[Int]`. Use a list of
serializable values to send set members across a JSON or policy boundary.

### Ordered set costs

Every new ordered set spends one unit of the shared sequence allowance
per distinct member. Building a new set from an existing set costs one
unit per retained member again. Union, intersection and difference
charge the members of the result. Members excluded by the operation
and repeated values use no additional result slots.

~~~thirsty
import "thirst::collections" as c
drink left = c.set([1, 1, 2])
drink right = {n for n in [2, 3, 3]}
drink both = c.set_union(left, right)
drink common = c.set_intersection(left, right)
drink only_left = c.set_difference(left, right)
pour size(both)
pour size(common)
pour size(only_left)
~~~

The two inputs cost two units each. The results cost three, one and
one, for a total of nine. With `--max-total-sequence-units 9` the example
prints 3, 1 and 1 on separate lines. With eight units it stops before
printing. Both runs need a policy allowing the import and standard
output, plus the host authority to print.

### Testing membership

```thirsty
import "thirst::collections" as c
enum Permission { Read, Write }
drink rights: Set[Permission] = c.set([Permission.Read])
pour c.has(rights, Permission.Read)
pour c.has(rights, Permission.Write)
pour c.has(rights, "Permission.Read")
```

The three queries print `True`, `False` and `False`. The last query uses a
string. It is distinct from the enum member even though they display alike.
Membership only inspects data. A successful lookup grants no authority to
perform an effect.

Both dictionaries and sets use the same key comparisons. A valid missing key
returns `False`. A mutable or excessively nested key raises a recoverable
error even when the collection is empty. A lookup leaves the collection and
its iteration order unchanged.

### Converting text and binary data

A byte count, a character count and a text allocation can differ. This
example decodes the four bytes of a wave symbol, encodes the character
again, then copies its bytes into a tuple and a list.

~~~thirsty
import "thirst::collections" as c
drink wave = c.decode_utf8([240, 159, 140, 138])
drink packet = c.encode_utf8(wave)
drink parts = c.tuple(packet)
drink octets = c.to_list(parts)
pour size(octets)
pour length(wave)
~~~

The program prints `4` and `1`. The UTF-8 bytes, tuple and list each
use four units. The decoded character uses two UTF-16 units. With
`--max-total-sequence-units 14` both hosts finish. With 13 they stop
before either output. Calling `c.bytes(octets)` would cost four more
units. Use `decode_utf8` directly on a list of byte values when the
intermediate Bytes value is unnecessary.

Only integers from 0 to 255 are valid bytes. Decoding rejects malformed
UTF-8 and preserves an initial byte order mark. Tuple and list conversion
copies the outer sequence in iteration order and retains shared children.
See [conversion limits](EXECUTION_CONTROL.md#total-sequence-results-in-one-run).

### Dictionary snapshots

Use `keys`, `values` and `items` when you need a list in dictionary
insertion order. The lists keep their original order after the dictionary
changes. A nested list still refers to the same child in either container.

~~~thirsty
import "thirst::collections" as c
drink stock = {"tea": 3, "water": 5}
drink pairs = c.items(stock)
drink copy = c.dict(pairs)
pour c.keys(copy)
pour c.values(copy)
~~~

This prints `['tea', 'water']` and `[3, 5]`. For two entries, the items
list and its two pairs cost six sequence units. The keys and values
cost two more each. Reconstructing the dictionary spends a step per
input pair and checks dictionary capacity. It creates no sequence result.
A duplicate key stops construction with a recoverable error.

### Combining collections

To find every distinct identifier in two paired columns, zip the rows,
flatten the pairs, then keep the first occurrence of each identifier.

~~~thirsty
import "thirst::collections" as c
drink pairs = c.zip([1, 2, 9], [1, 3])
drink identifiers = c.flatten(pairs)
pour c.unique(identifiers)
~~~

This prints `[1, 2, 3]`. The shortest column ends after two rows, so
`9` never enters the result. With `--max-total-sequence-units 13`, the
rows use six slots (two rows and four cells), the flattened list uses
four, and the three distinct identifiers use the rest. With twelve
units, the host stops before printing. Empty results cost zero.

### Portable collection behavior

Both hosts preserve first occurrence order for unique values and set union.
Intersection and difference follow the left operand. Equal numeric keys
keep their first representation, so a Bool encountered before an equal
Int stays a Bool. For example, `c.to_list(c.set([-0.0, 0]))` produces
`[-0.0]` on both hosts. Dictionary items and zip rows are immutable tuples.
The children of a shallow copy retain any writable type restrictions.

Portable dictionary keys, `group_by` results used as keys, `set` members and
`unique` inputs accept `none`, booleans, integers, finite floats, strings,
bytes, enum values, and tuples or ordered sets of these values. Tuples
compare by position, bytes by content, enums by identity and sets by
membership regardless of insertion order.
For example, `c.unique([c.tuple([true]), c.tuple([1])])` keeps the first
tuple. A tuple containing a list or dictionary is invalid as a member.

Each key or member can contain up to 100,000 values including the root at depth
zero. Nesting can reach depth 64. A shared child counts each time it occurs.
Bytes, strings and enum members each count as a single value. Collection
lookups never traverse an enum payload. Checking a bytes key charges
one execution step per started block of 256 bytes. These limits also apply to
keys validated by the reference collection library. Exceeding either limit
raises a recoverable error. Exhausting the host step budget stops execution.

`filter` tests the truth of each callback result, including empty collections.
`reduce` folds from the left. An explicit `none` counts as an initial value.
With no initial value, a singleton returns its member without a callback.

`flatten` descends only into lists and tuples inside the input. It repeats
shared branches and rejects a reference back to an active ancestor. Each
visited member counts toward the 1,000,000 visit limit, including empty
containers. `zip` uses the shortest input and rejects more than 1,000,000
cells before allocating rows. Zero inputs produce an empty list. The host
can stop traversal earlier when the execution budget runs out.

For a stable exchange format use `json.stringify` on JSON-compatible values.
The reference and governed Node hosts use the same string quotation rules
inside lists, dictionaries, tuples and ordered sets. A direct `pour` of a
string still prints the text without surrounding quotes.

### Permission report

The packaged example reads one line of JSON and compares declared and
observed labels. Each list accepts up to 256 strings of 1 to 128 characters.
Only the supplied policy can authorize the imports and console operations.
The input labels have no authority. Output counts all events, then lists
distinct labels in first occurrence order within each group.

Run from the repository root in a POSIX shell.

~~~sh
cd src/utf/examples/permission_report
thirsty run main.thirsty --policy policy.tarl --authority reviewer < events.json
thirsty build main.thirsty --policy policy.tarl
thirsty run-js main.js --policy policy.tarl --authority reviewer < events.json
~~~

In PowerShell, pipe `Get-Content -Raw events.json` into each run command
and omit the input redirection. The supplied sample produces these fields.

~~~json
{"events":3,"distinct":2,"used":["read inbox"],"unused":["write stdout"],"undeclared":["write audit"]}
~~~

## Reservoir operations

The reference and governed Node hosts evaluate the operand of each prefix
expression once. These expressions need no import. Calls in the operand
still require their usual permissions.

| Expression | Result and mutation |
|---|---|
| `flood value` | Return the same reservoir if given one. Otherwise create a new reservoir containing just that value. |
| `drip values` | Remove and return the last element of a nonempty reservoir. Return `none` for an empty reservoir or any other kind of value. |
| `evaporate values` | Clear a reservoir or dictionary in place and return `none`. Other values are left alone. A typed `Quenched[T]` wrapper rejects clearing to preserve its required fields. |

~~~thirsty
drink values: Reservoir[Int] = [3, 5]
drink alias = flood values
pour (drip alias)
pour values
evaporate alias
pour values
~~~

This prints `5`, `[3]`, and `[]`. Clearing the reservoir keeps its element
contract, so a later append through either name must still supply an `Int`.
The two-argument function `r.flood(queue, value)` below appends an element.

Both the reference and governed Node hosts can import `thirst::reservoir`.
The import needs an allowing TARL decision.

| API | Behavior |
|---|---|
| `size(reservoir)` | Return the current element count |
| `get(reservoir, index)` | Read a zero-based Int index. A negative or out-of-range index returns `none` |
| `push(reservoir, value)` | Append in place and return the new length |
| `flood(reservoir, value)` | Append in place and return the same reservoir |
| `pop(reservoir)` | Remove and return the last element, or return `none` when empty |

The builtin `push` and namespace `push` and `flood` share the same
1,000,000-element ceiling. Typed aliases enforce the element contract before
an append. An unsuccessful append preserves the reservoir and its aliases.
A successful pop makes one slot available again.

~~~thirsty
import "thirst::reservoir" as r
drink queue: Reservoir[Int] = [3]
drink same = r.flood(queue, 5)
pour r.pop(same)
pour r.get(queue, 0)
~~~

This prints `5` and `3` when policy admits the import and stdout writes.

## Reservoir comprehensions

On the reference and governed Node hosts, a comprehension builds a fresh
reservoir from an iterable. The optional `thirsty` clause filters entries.
The hosts can limit the number of produced entries with
[`--max-comprehension-entries`](EXECUTION_CONTROL.md#comprehension-entry-limits).
The same limit applies to dictionary and ordered set comprehensions.
[`--max-total-comprehension-entries`](EXECUTION_CONTROL.md#total-selected-rows-in-one-run)
limits selected rows across all three forms in a run. Exceeding that
shared budget stops the run before another projection can execute.

```thirsty
drink values = [1, 4, 6]
drink selected: Reservoir[Int] = [value * 3 for value in values thirsty value > 2]
pour selected
```

The example prints `[12, 18]`. The source expression runs once in the
enclosing scope. Each iteration creates a fresh, immutable binding, evaluates
the filter, and evaluates the projection only for a selected entry. A closure
created in an iteration retains that iteration's binding. A comprehension
can contain another comprehension, and its output shares any objects
returned by the projection.

Iteration follows `for` semantics. Lists yield their elements, strings yield
Unicode code points, and dictionaries yield keys in insertion order.
`E025` identifies a known noniterable. A filter follows the usual condition
rules, including `E024` for a known non-Boolean value and truthiness for
`Any`. A Boolean guard can narrow the projection's type, for example when
selecting the successful members of a reservoir of `Result` values.

A comprehension uses the current policy, callable effect bounds, and the
host's execution budget, including iterations that produce no output entry.
An error leaves its partial reservoir unavailable to the caller. Effects the
host already admitted retain their own outcomes. Standalone JavaScript
compilation and Shadow equivalence reject the new syntax until those
targets model its iteration and result.

## Dictionary comprehensions

A dictionary comprehension uses `key: value` to build ordered entries.

```thirsty
drink prices = {"apple": 2, "pear": 4, "plum": 6}
drink selected = {name: prices[name] * 2 for name in prices thirsty prices[name] > 2}
pour selected["pear"]
```

This prints `8`. Each selected iteration evaluates its key first. An invalid
or duplicate key raises an error before that entry's value runs.
The completed dictionary preserves insertion order. It becomes available
to the caller when construction succeeds.

Both hosts use the ordinary dictionary key rules, including the collision
between `1` and `true`. Both accept plain and payload enum keys. Filters,
binding scope, effect admission and execution budgets work as in reservoir
comprehensions.

## Ordered set comprehensions

Use braces with a single projection to keep the first occurrence of each
selected value. A colon between two projections builds a dictionary instead.
An empty pair of braces still creates an empty dictionary.

~~~thirsty
drink teams = [["read", "write"], ["read", "retired"]]
drink active: Set[String] = {role for team in teams for role in team thirsty role != "retired"}
for role in active { pour role }
~~~

The program prints `read` and then `write`. Comparing names never grants
authority to read or write anything. This syntax builds a set directly.
Calling collection library functions still requires an admitted import.

The checker rejects projections known to produce mutable members. When
the type is dynamic, each selected member is checked before the next
iteration. A bad member stops construction and closes active iterators.
Every selected row counts toward the host limit, even when its value
duplicates an earlier one. A filter that rejects a row skips the projection.
Repeated members keep their first representation and position.

## Chaining comprehension clauses

Reservoir, ordered set and dictionary comprehensions accept successive `for`
clauses. Start each later source in the scope of the earlier bindings. A
`thirsty` filter applies to the immediately preceding binding and runs
before the next source or the final projection.

~~~thirsty
drink groups: Reservoir[Reservoir[Int]] = [[1, 2], [3, 4], [5, 6]]
drink values: Reservoir[Int] = [
    value * 10 for group in groups thirsty group[0] > 1
    for value in group thirsty value % 2 == 0
]
pour values

drink lookup: Dict[String, Int] = {
    prefix + label: 1 for prefix in ["a", "b"] for label in ["1", "2"]
}
for key in lookup { pour key }
~~~

Both hosts print `[40, 60]`, then `a1`, `a2`, `b1`, and `b2` on
separate lines. A later source runs once per surviving combination of earlier
bindings. If a later clause reuses a name, its source sees the earlier
binding and its filter and projection see the new one. Captured bindings
stay distinct across iterations.

The checker carries type refinements from earlier filters into later clauses.
Each iteration is charged to the execution budget on both hosts, including
iterations filtered out. Ordinary failures close active generator cursors
from the innermost clause outward. Terminal governance denials follow the
existing rules for skipping guest finalizers.

## Lazy integer ranges

Import `thirst::range` and call `between(start, stop, step)`. The
default step is 1. The range includes its start and excludes its stop. A
negative step counts down. Matching endpoints or a step that points away
from the stop produce an empty range. The bounds and step must be exact
`Int` values of at most 4096 bits, and the step must be nonzero.

```thirsty
import "thirst::range" as ranges
drink labels = ["one", "two", "three"]
drink indexes: Range = ranges.between(0, 3)
drink squares = {labels[i]: (i + 1) * (i + 1) for i in indexes}
pour squares["three"]
```

This prints `9` on both hosts. A `Range` stores its three bounds and
can be iterated again from the start. `start`, `stop`, and `step`
are read-only fields. Ranges compare by their stored bounds. Use them in
`for` loops and reservoir, dictionary or set comprehensions. Each iteration consumes the
host's step budget, including iterations that a comprehension filters out.
The range itself uses constant space in the number of elements. A
comprehension still allocates its result.

TARL approves the import on target `thirst::range`. Range construction,
field reads, and traversal are ordinary computation and can run inside an
empty function effect bound. Effects inside a loop or comprehension still
require their own authority. Where the reference host projects a range into
a policy context, it projects the bounds without enumerating the values.


### Range indexing and lazy slices

A range can describe billions of positions while keeping just three bounds.
Read its exact count with `values.length`, `length(values)` or `size(values)`.
Negative indices count from the end. A slice returns another replayable
`Range`, so it can be indexed or sliced again before iteration.

~~~thirsty
import "thirst::range" as ranges
drink values: Range = ranges.between(3, 14, 3)
drink recent: Range = values[::-2]
pour values.length
pour values[-1]
pour [i for i in recent]
pour [i for i in recent]
pour values[:] == values
~~~

This prints `4`, `12`, `[12, 6]` twice, and `True`. An index outside the
range fails. Slices clip their bounds and reject a zero step. Full
forward slices preserve the original stop, even when the step would
pass it. The resulting start, stop and multiplied step must each fit the
4096-bit limit. Invalid slices raise a recoverable error.

### Reading and removing items

`get(value, index)` reads the same item as `value[index]`. Both forms
require an exact integer for a sequence, including a lazy range. A
negative index counts from the end. Dictionary reads use the key as
given. Read a module export by its string name. Missing keys and
out-of-range positions raise recoverable errors.

~~~thirsty
import "thirst::range" as ranges
drink slots = ranges.between(2, 20, 3)
drink pending: Reservoir[Int] = [4, 9]
pour get(slots, -1)
pour get("café", -1)
pour get({"ready": 3}, "ready")
pour pop(pending)
pour pending
pour pop(pending)
pour pop(pending)
~~~

This prints `17`, `é`, `3`, `9`, `[4]`, `4` and `None`. All aliases see
`pop` remove the last item. An empty reservoir returns `none`. The
element type still applies to future writes.

The module helper `thirst::reservoir.get` accepts only reservoirs and
returns `none` for negative or out-of-range positions.

### Membership with contains

Use `contains(value, item)` to test whether a collection includes an item.
A dictionary searches its keys. A string searches for a substring. Bytes
accept a byte value or a consecutive sequence of bytes.

~~~thirsty
import "thirst::range" as ranges
import "thirst::collections" as c
drink slots = ranges.between(2, 20, 3)
pour contains(slots[::-1], 17)
pour contains(slots, 18)
pour contains("write stdout", "stdout")
pour contains(c.bytes([65, 66, 67]), c.bytes([66, 67]))
pour contains({"read": 1}, "read")
~~~

The results are `True`, `False`, `True`, `True` and `True`. Both hosts
check a range using its bounds and step, even for a reversed slice.
Lists, tuples and lazy producers stop on the first match. A successful
early return closes a suspended generator under the caller's authority.
Errors from cleanup can prevent the result from being returned.

#### Comparing membership candidates

A search also spends steps comparing each candidate with the requested
value. Strings and nested sequences use the same comparison budget as
direct equality. A match leaves later candidates unexamined.

~~~thirsty
drink entry = ["read", "inbox"]
drink grants = [entry, ["write", "archive"]]
pour contains(grants, ["read", "inbox"])
pour contains(grants, ["write", "inbox"])
~~~

The first search prints `True` and the second prints `False`. Finding a
matching entry only answers a data question. Permission to perform the
action still comes from the host policy.

## Shared task operations

Import `thirst::tasks` to join, check or cancel tasks from either the DNS or
HTTPS adapter on the reference and governed Node hosts. `join(task)` consumes
the task and returns its adapter result. When the checker knows the result type
of a `Task[T]`, it infers `T` for the call, including calls through an
inferred alias of `tasks.join`. An explicit callable can specialize both
types, such as `Callable[Task[Tuple[String]], Tuple[String]]`. An argument of
type `Task[Any]` yields an `Any` result.

```thirsty
import "thirst::async_dns" as dns
import "thirst::tasks" as tasks

drink pending = dns.begin("localhost", 5000)
drink finish = tasks.join
drink addresses: Tuple[String] = finish(pending)
for address in addresses { pour address }
```

Grant `import` on both namespaces, `network` on
`thirst::dns.lookup:localhost.`, and `write` on `stdout` for this example.
`ready(task)` reports whether work has completed, with the same Boolean
result for success and failure. The task remains available to join or
cancel afterward. Both readiness and result delivery require the
original target's network authority under the creator and live consumer
restrictions. Joining checks again immediately before releasing the outcome.
`cancel(task)` retires the task using the holder's active handle and
requires no network grant.

### Waiting on a group

`wait_any(timeout_ms, first[, second, third, fourth])` returns the
zero-based index of a completed task. It accepts one to four distinct,
active tasks and a timeout from 0 to 15000 milliseconds. A timeout of 0
checks the current group once. A return value of `-1` means the wait
expired. If several tasks are already complete in a check, the first one
in the argument order wins. Failed tasks count as complete, and joining
the selected task is where the result or error is delivered.

```thirsty
import "thirst::async_dns" as dns
import "thirst::tasks" as tasks

drink pending = [dns.begin("localhost"), dns.begin("localhost")]
drink selected = tasks.wait_any(5000, pending[0], pending[1])
thirsty (selected >= 0) {
    drink addresses = tasks.join(pending[selected])
    pour length(addresses) > 0
    tasks.cancel(pending[1 - selected])
}
```

The same grants as the preceding example apply. A group may mix DNS and
HTTPS tasks. Before the wait and again before revealing the index or
timeout, the host checks each candidate's original network target under
its creator's restrictions and the current caller's restrictions. The
wait leaves all tasks available for later joins or cancellation and
honors the run's execution limits.

Use `wait_all(timeout_ms, first[, second, third, fourth])` when every
task must complete before execution continues. It returns `True` when the
whole group has completed or `False` when the timeout expires with one or
more tasks pending. Use 0 to check without waiting. The same group limits,
network authority checks, and execution limits apply. The wait shares a
single timeout across the group. An error still counts as a completion,
and each task stays available for a separate `join` or `cancel`.

```thirsty
import "thirst::async_dns" as dns
import "thirst::tasks" as tasks

drink first = dns.begin("localhost")
drink second = dns.begin("localhost")
thirsty (tasks.wait_all(5000, first, second)) {
    pour length(tasks.join(first)) > 0
    pour length(tasks.join(second)) > 0
} hydrated {
    tasks.cancel(first)
    tasks.cancel(second)
}
```

## Asynchronous HTTPS tasks

Use `thirst::async_https` to start a certificate-verified GET or POST against
a pinned numeric peer while the program continues. `begin_get(url, peer[,
timeout_ms, max_bytes])` and `begin_post(url, peer, body[, media_type,
timeout_ms, max_bytes])` return opaque `Task[Dict[String, Any]]` handles.
`join(task)` consumes the handle and returns a dictionary with `status`
as an `Int` and `body` as immutable `Bytes`.

```thirsty
import "thirst::async_https" as https

drink request: Task[Dict[String, Any]] = https.begin_get(
    "https://app.example/report", "192.0.2.10", 5000, 1024
)
pour "Request started"
drink response = https.join(request)
pour response["status"]
```

This example uses documentation addresses. A deployment selects its own
certificate name, network peer, and policy. Grant `import` on
`thirst::async_https` and `network` on the exact
`thirst::https.get:https://app.example/report via 192.0.2.10` target for this
example. The POST target also includes the normalized media type and the
SHA-256 digest of the original upload bytes. The TLS worker honors the
existing request validation, reply limits, and redirect behavior. Use a
separate `write` grant for stdout.

The network grant is checked at dispatch. Joining checks it under the
creator's and live consumer's restrictions, then checks again immediately
before delivering the result. `cancel(task)` retires the work without a
network grant or response disclosure. Exiting the run reaps pending workers.
A peer may already have acted on a POST before cancellation succeeds.

DNS and HTTPS share a four-task limit per run, including completed tasks
whose results are unclaimed. `Task[Any]` can hold either kind. Each adapter
accepts only its own tasks for join and cancellation.

## Asynchronous DNS tasks

Import `thirst::async_dns` to start bounded system-resolver work while the
program continues. `begin(host[, timeout_ms])` returns an opaque
`Task[Tuple[String]]`. `join(task)` waits for its immutable sequence of
addresses and consumes the task. Output uses the same sorted, deduplicated
address profile as `thirst::dns.lookup`.

```thirsty
import "thirst::async_dns" as dns

drink pending: Task[Tuple[String]] = dns.begin("localhost", 5000)
pour "Lookup started"
drink addresses: Tuple[String] = dns.join(pending)
for address in addresses { pour address }
```

Grant `import` on `thirst::async_dns`, `network` on
`thirst::dns.lookup:localhost.`, and `write` on `stdout` for this example.
The first network decision authorizes dispatch. Before waiting and again
just before delivery, joining rechecks that exact network target under
both the creator's and the live consumer's
restrictions before returning any addresses. The task can be passed as
`Task[Any]` or `Task[Tuple[String]]`. Its result is consumable once.
An unrelated value passed through `Any` cannot impersonate a task.

A run may hold four tasks at a time, including completed results waiting
to be joined. `cancel(task)` retires a held task and waits for the resolver
worker to be reaped. It grants no DNS access and returns no DNS data.
A consumed task or one held across execution boundaries gives an ordinary
error. Both hosts cancel and reap outstanding workers when the owning run
ends. Lookup timeout and failure are ordinary errors. Policy and execution
stops remain terminal.


## Lazy producers with `thirst::iter`

Call `iter.unfold(initial_state, step)` to create an `Unfold` value.
A traversal calls `step(state)` only when the next item is needed. Return
`[item, next_state]` to yield one item, or return `none` to end the traversal.
A returned list can contain `none` as its item. Other return shapes raise
an ordinary execution error.

```thirsty
import "thirst::iter" as iter

glass step(n: Int) effects [] {
    thirsty (n == 4) { return none }
    return [n * n, n + 1]
}

drink squares: Unfold[Int] = iter.unfold(0, step)
pour [square for square in squares thirsty square > 0]
```

This prints `[1, 4, 9]` on the reference and governed Node hosts. Grant
`import thirst::iter` and `write stdout` to run the example. Either
comprehension form or a `for` loop can consume the producer. Construction
performs no pulls, and leaving a loop early stops further pulls. Each
traversal starts with the same initial value, retaining references to mutable
state. A callback that mutates captured values can give a different result on
a later traversal. The producer retains its current state during traversal.
A comprehension still stores its result.

Each pull calls an ordinary guest function under the restrictions captured
where the producer was made and where the function was defined, together
with the consumer's restrictions. It consumes the active run's execution
budget. Effects in the callback require the same authorization as a direct
call. For example, a callback that uses `sip` requires `read stdin` for each
line it requests. A budget stop or policy denial remains terminal.

`Unfold[T]` gives loop and comprehension bindings an item type. The host
checks each produced item before the loop body, filter, or projection can
see it. Binding the annotation makes zero pulls. Initial and next state
retain their normal dynamic semantics. A bad item raises an ordinary error
after the step has run. Effects the step already completed remain in effect.

The item contract follows the producer's identity through aliases, including
aliases created before the annotation or held as `Any`. The bare `Unfold`
and `Unfold[Any]` spellings check producer identity and leave existing item
contracts in force. Incompatible concrete contracts on the same producer
are refused without changing its prior contract. A yielded mutable item,
such as a `Reservoir[Int]`, retains its usual write checks through aliases.

### Lazy stream operators

| Operation | Pull behavior |
|---|---|
| `iter.take(values, count)` | Yield at most the requested number of items without requesting an additional upstream item. A zero count leaves the source unopened. |
| `iter.map(values, transform)` | Apply a one-argument function to each item as the consumer requests it. |
| `iter.filter(values, predicate)` | Yield only the items for which the one-argument predicate returns `true`. Other predicate results must be `false`. |

These operations accept an `Unfold`, including guest generators and
file line streams, and return a replayable `Unfold`. Construction makes
no pulls. Each traversal opens its own upstream cursor. A count must be
a nonnegative `Int`. The operators retain no intermediate collection.
Annotate the returned value with `Unfold[T]` to enforce its item type
before delivery. Mapped callbacks determine the resulting item values.

```thirsty
import "thirst::iter" as iter

glass next_number(n: Int) effects [] { return [n, n + 1] }
glass even(n: Int) -> Bool effects [] { return n % 2 == 0 }
glass square(n: Int) -> Int effects [] { return n * n }

drink numbers: Unfold[Int] = iter.unfold(1, next_number)
drink selected = iter.filter(numbers, even)
drink first_three: Unfold[Int] = iter.take(iter.map(selected, square), 3)
for n in first_three { pour n }
```

Grant `import thirst::iter` and `write stdout` to print `4`, `16`, and `36`
on separate lines. Pulls preserve restrictions from the operator's creator,
the upstream producer and callback definitions, and the live consumer.
Rejected items still consume execution steps. Normal exhaustion, early loop
exit, and recoverable errors dispose of an active upstream generator.
A terminal governance denial or execution stop abandons the chain and
prevents further guest finalizers from running.


## Suspended generator functions

Declare a generator with `glass*`. Calling it binds arguments and creates
an `Unfold` producer. Its body runs when a loop or comprehension requests
an item. `yield` delivers that item and pauses the body at the same location.
The next request resumes the body with its local variables intact. Reaching
the end or using `return;` finishes the traversal.

```thirsty
drink mut closed = 0
glass* squares(count: Int = 4) -> Unfold[Int] effects [] {
    drink mut n = 0
    cleanup {
        refill (n < count) {
            yield n * n
            n = n + 1
        }
    } finally {
        closed = closed + 1
    }
}

drink values = squares()
for value in values { break }
pour closed
pour [value for value in values thirsty value > 0]
pour closed
```

With `write stdout` allowed, this prints `1`, `[1, 4, 9]`, and `2` on
separate lines on both hosts. Each traversal runs the finalizer once.
A new traversal starts with fresh body locals and the
same bound arguments and lexical references. Breaking a loop discards that
traversal. The body runs only as far as needed for the items requested.
An `Unfold[T]` annotation checks every delivered item, including dynamic
values, and the checker carries `T` into the consumer.

Each resumption uses the current run's limits and the combined restrictions
of the defining scope, the call that created the producer and the consumer.
Ordinary `spillage` handlers can continue after a recoverable failure.
A `cleanup` body can suspend across yields. Reaching the end of the body,
leaving the traversal with `break` or `return`, and ordinary errors all
run entered finalizers from the inside out. `continue` in the consuming loop
keeps the traversal open. A finalizer runs under the same live limits and
effect restrictions as a pull. During close, ordinary finalizer failures
unwind through the entered finalizers and reach the consumer. Recovery
handlers inside an active finalizer still work. If the consumer and finalizer
both raise ordinary errors during close, the consumer's error reaches its
handler.

A policy denial or execution stop ends the traversal and skips remaining
guest finalizers. A terminal failure during close also takes precedence over
an ordinary error that was already being handled. A finalizer cannot yield.
A finalizer entered across suspension can use its own loops and cannot
transfer control to an enclosing loop.

Use `glass*(...)` without a declaration name to make a generator value.
Both forms support default and named arguments, `Unfold[T]` return types,
and `effects` bounds. An anonymous generator captures its defining scope
and can be passed as a callback or returned by a function.

```thirsty
glass make_range(start: Int) {
    return glass*(count: Int = 3) -> Unfold[Int] effects [] {
        drink mut i = 0
        refill (i < count) {
            yield start + i
            i = i + 1
        }
    }
}

drink values = make_range(10)
pour [item for item in values(count: 2)]
```

With `write stdout` allowed, this prints `[10, 11]` on both hosts. The producer
body starts when the comprehension asks for its first item.

On the reference and governed Node hosts, a fountain can declare a generator method. Use
`this` or an explicit leading `self` to access the receiver. The bound
method can be saved or passed as a callback. A call checks its arguments
and captures the receiver and argument values. Each traversal starts with
fresh local bindings and reads the live fields of that same receiver.

~~~thirsty
fountain Counter {
    drink start: Int = 10

    glass* values(self, count: Int = 3) -> Unfold[Int] effects [] {
        drink mut offset = 0
        refill (offset < count) {
            yield self.start + offset
            offset = offset + 1
        }
    }
}

drink counter = new Counter()
drink values = counter.values(count: 2)
pour [value for value in values]
counter.start = 20
pour [value for value in values]
~~~

Both hosts print `[10, 11]` and `[20, 21]` with stdout allowed.
The method's effect bound, the restrictions captured by the instance and
producer call, and the consumer's restrictions all apply to pulls and
finalizers. The `init` method must finish synchronously and cannot be a
generator.

Fountains use the same constructor and method rules on both hosts.
A constructor checks its arguments before evaluating field defaults, then
runs the synchronous initializer. Detached methods retain their receiver and
its construction restrictions. A governed method supplies its receiver to
TARL under the leading receiver name (usually `self`) or under `this`.
For example, a policy can match `self.fields.status` when a method uses `self`.
A fountain uses identity equality and displays as `<Name fountain>`.
Field names must be unique within a fountain. Annotated fields check
assignments, including when the value is dynamic. An unset field starts at `none`.
Use a policy-bound Node build to compile fountains.

## Checking fountain constructor arguments

A stable factory carries the parameter types from its own declaration. The
checker excludes the receiver, matches named inputs to parameters and honors
defaults. You can call the factory directly, use `new` or pass a single value
through a pipeline. The same checks follow immutable aliases and stable source
module exports. A function can refer to a later fountain whose parameter
type names an immutable alias declared before that fountain. The alias
stays local to the declaration during this check. It does not become
available to ordinary expressions earlier in the program.

~~~thirsty
fountain Ticket {
    number: Int = 0
    glass init(self, base: Int, offset: Int = 1) {
        this.number = base + offset
    }
}
drink issue = Ticket
drink first: Ticket = new Ticket(offset: 3, base: 4)
drink nextTicket = 9 |> issue
pour first.number
pour nextTicket.number
~~~

The first ticket prints `7` because the names select the parameters even in
reverse order. The pipeline prints `10` because the omitted offset defaults to
one. Calling `issue()` reports E030. Passing `"9" |> issue` reports E021.
An unknown argument such as `issue(cost: 2)` reports E901.

## Passing a factory as a value

`Item` creates an instance when called. Passing `Item` itself to a
parameter of type `Item` reports E021 with `Constructor[Item]` in the
diagnostic. For a zero-argument factory use `Callable[Any]` to pass the
factory, then check the result as it enters the typed binding.

~~~thirsty
fountain Item {}
drink Factory = Item
glass create(make: Callable[Any]) -> Item {
    drink value: Item = make()
    return value
}
drink first: Item = create(Factory)
drink second: Item = Factory()
pour [first, second]
~~~

With stdout allowed both hosts print `[<Item fountain>, <Item fountain>]`.
The callback contract uses the initializer's explicit parameter types
and an `Any` result on both hosts. A direct call through the immutable
alias has the declared instance type. In `[Factory for Factory in [first]]`
the loop variable supplies the instance. In `[Factory for n in [1]]`
the outer name supplies the constructor. Only the first expression can
initialize a `Reservoir[Item]` directly.

The checker keeps explicit `Any` and mutable factory references dynamic.
Both runtime hosts still check the actual inputs before evaluating field
defaults. A factory stored behind a callable annotation follows that
annotation's own contract. Field access and detached methods remain gradual.

## Named fountain instance types

Use the name of a fountain in a binding, parameter, return, or nested collection
annotation. A type alias keeps the identity of the original declaration.
An immutable constructor alias also keeps that identity when initialized
directly from a fountain, another such alias, or an immutable fountain export.
The reference interpreter resolves imported types after authorizing the
import. Both hosts check the declaration identity when values cross typed
boundaries, including values received through `Any`. Two same-named fountains
in different scopes or source modules remain distinct even if their fields match.

~~~thirsty
fountain Account { balance: Int = 0 }

glass open() -> Account { return new Account() }
glass read(account: Account) -> Int { return account.balance }

drink account: Account = open()
~~~

## Iterating over a fountain

Declare `fountain Name implements Iterable` and implement one zero-argument `iterate` method. The method
uses `glass` to return an `Unfold`, or `glass*` to yield items. It can declare an
effect bound. Contract clauses require a projectable result, which a lazy
`Unfold` does not provide. Loops and both comprehension forms call the method once
per traversal. The receiver follows the regular fountain conventions.

~~~thirsty
fountain Countdown implements Iterable {
    drink start: Int = 3

    glass* iterate(self) -> Unfold[Int] effects [] {
        drink mut remaining = self.start
        refill (remaining > 0) {
            yield remaining
            remaining = remaining - 1
        }
    }
}

drink countdown = new Countdown()
pour [number for number in countdown]
~~~

With stdout allowed, both hosts print `[3, 2, 1]`. The fountain declares the protocol
in its header. An ordinary fountain can still use `iterate` as a named method.

Each traversal calls the factory under ordinary method and receiver restrictions.
The same restrictions, the producer's defining scope, and the consumer's
restrictions stay active during pulls and cleanup. This applies when the method
hands back a producer that already existed. The underlying `Unfold` keeps its item
checks and its lazy traversal behavior. A non-`Unfold` result raises a type error
before the consumer sees an item. An ordinary exit closes entered generator
cleanup. A terminal governance denial or execution stop abandons it.

## Exhaustive enum dispatch

Use `match (value) as EnumName` to select a branch for an enum variant:

```thirsty
enum Decision { Admit, Defer, Refuse }

glass status(decision: Decision) -> String {
    match (decision) as Decision {
        case Admit { return "continue" }
        case Defer { return "hold" }
        case Refuse { return "stop" }
    }
}

pour status(Decision.Defer)
```

Declare each variant exactly once. A case label is relative to the enum
constructor after `as`, which may be qualified through a source import. The
checker reports missing, duplicate, or unknown labels when it knows the enum.
Both hosts verify coverage and the subject's exact enum identity before
entering any case, including when the subject or constructor arrives through
`Any`. The subject and constructor are evaluated once in source order.

Each case has a lexical scope. Exactly one case runs, and its block supplies
the statement's result. Return, loop transfer, and generator suspension work
inside a case. The checker carries forward assignments shared by all cases
that can continue. The selected case runs under the active authorization and
effect restrictions.

### Enum variants with typed payloads

Variants can carry named fields. Construct a value by calling the variant and
extract its fields by naming local bindings in a match case.

```thirsty
enum Outcome { Waiting, Ready(count: Int, label: String), Failed(reason: String) }

glass describe(value: Outcome) -> String {
    match (value) as Outcome {
        case Waiting { return "waiting" }
        case Ready(n, title) { return title }
        case Failed(message) { return message }
    }
}

drink report: Outcome = Outcome.Ready(label: "packed", count: 4)
pour describe(report)
```

Variant constructors check field types before publishing a value. Constructors
take positional or named arguments. Case bindings are read-only and follow field
declaration order. A case without a binding list ignores its payload. Matching
checks every explicit binding list before running the selected case. Payload
slots are immutable, while nested collections retain their declared write
contracts. Values have identity equality. Compare their destructured fields to
compare their contents.

Keep the original value or an alias when you use a payload as a key.
Two calls to `Outcome.Ready(4, "packed")` create distinct keys even though
both display as `Outcome.Ready`. Mutating a list held in a payload preserves
the key. A variant without fields, such as `Outcome.Waiting`, always
selects the same member of its declaration.

The governed context records the variant, ordered field names, and named
`fields` values, with the enum's nominal declaration identity. A policy can
check paths such as `result.variant` and `result.fields.count`. The live
snapshot checks apply to nested fields, and dotted keys cannot add fields to
the declared payload. Existing enums made solely of names keep their original
context representation.

## Leaving or skipping a loop

Use `break` to leave the innermost loop, or `continue` to advance to
its next iteration. Both work in `for`, iterator-style `refill`, and
condition-style `refill`, and `times` on the reference and governed Node hosts.

```thirsty
import "thirst::range" as ranges
for n in ranges.between(1, 1000000000) {
    thirsty (n == 2) { continue }
    thirsty (n == 4) { break }
    pour n
}
```

This prints `1` and `3`. The loop advances through the range as needed.

In `refill (initializer; condition; update)`, the initializer,
condition, and update share a scope outside the body. A `continue`
runs the update before rechecking the condition, and a `break` skips it.
A `cleanup` finalizer runs before either transfer. If the finalizer or
body is stopped by governance or execution limits, the loop does not
advance. An ordinary `spillage` handler receives no error for either
transfer. Loop control belongs to the current function, so a function
declared in a loop may only target loops within its own body.

An interrupted iteration has no implicit result. In a three-clause loop,
a completed update supplies the iteration's implicit result.
The words are contextual. For example, `pour break` still reads a
binding named `break`, and a standalone reference can use `(break)`.
A semicolon after a transfer keeps it separate from a following expression.


## Repeating a block with `times`

```thirsty
drink mut copies = 0
times @"+\u{663}" {
    copies = copies + 1
}
pour copies
```

This prints `3` on both hosts. The count expression is evaluated once
before the body. A positive count repeats the block that many times.
Zero and negative counts skip the body. Each iteration counts against the
execution budget, including empty bodies and iterations that continue.

The reference count conversion is preserved for portable scalar values.
Integers retain their full precision, finite floats truncate toward zero,
and booleans count as one or zero. Text accepts an optional sign and
decimal digits, with single underscores between digits. Text may use Unicode
decimal digits and enclosing whitespace. Byte sequences use ASCII digits and
whitespace. An invalid count raises an ordinary error before entering the body.
Governed Node embeds the compiler's Unicode decimal table and Python integer
text limit and charges decoding work to the step budget.

A `break` exits the repeat loop, and a `continue` uses up that iteration.
Normal cleanup runs before the transfer. An effect denied while evaluating the
count stops execution before the body and bypasses guest recovery and cleanup.


## Reading standard input with `sip`

Use `sip` to read one line into a mutable text binding. The reference
and governed Node launchers support the same UTF-8 pipe and file inputs.

```thirsty
drink mut message: String
sip message
pour message
```

With a line containing `ready`, this prints `ready`. A host-selected
TARL policy can allow `read stdin` and `write stdout` independently.
Both launchers authorize each line before reading any of its bytes. If a
later read is refused, its line remains in the input stream. A function
with explicit effects must include `read "stdin"` to perform the read.
A denial bypasses guest handlers and finalizers.

For redirected input, the launchers accept LF, CRLF, and a final line without
a terminator. They read up to 65,536 bytes before the LF, counting a CR
toward the limit. An oversized line disables further reads in the same run.
Malformed UTF-8 and exhausted input are ordinary errors. A failed read leaves
the destination binding intact.

Both launchers can stop a blocked redirected pipe read at the run deadline.
The reference launcher starts a short-lived reader for each admitted line,
caps its read attempts by the remaining step allowance, and terminates and
reaps it on deadline or cancellation. The Node launcher enforces its deadline
at the process level. Concurrent readers can still split a line between them.
Bytes consumed before a stop are lost to the pipe. The reference REPL,
terminal and embedding APIs use their normal host input behavior.

For a Node artifact that contains `sip`, the launcher publishes an
exact copy of the verified program inside a private directory after setting
up process containment. The child verifies the copy before running it.
The OS input stream supplies the lines, and the policy subprocess
authorizes them without receiving their contents.


## A complete report application

From the repository root:

Save this explicit demonstration policy as `report-example.tarl`:

```tarl
policy data_report_example
when authority == "report-reader" and action == "import" and target == "thirst::collections" => ALLOW
when authority == "report-reader" and action == "import" and target == "thirst::json" => ALLOW
when authority == "report-reader" and action == "import" and target == "thirst::fs" => ALLOW
when authority == "report-reader" and action == "import" and target == "thirst::env" => ALLOW
when authority == "report-reader" and action == "read" and target == "thirst::env.get:THIRSTY_REPORT_INPUT" => ALLOW
when authority == "report-reader" and action == "read" and target == "thirst::fs.read_file:src/utf/examples/data_report/orders.json" => ALLOW
when authority == "report-reader" and action == "write" and target == "stdout" => ALLOW
when true => DENY
```

```powershell
.venv\Scripts\python.exe -m utf.thirsty_lang.cli run src/utf/examples/data_report/main.thirsty --policy report-example.tarl --authority report-reader
thirsty build src/utf/examples/data_report/main.thirsty --target js --policy report-example.tarl
thirsty run-js src/utf/examples/data_report/main.js --policy report-example.tarl --authority report-reader
```

The checked-in `orders.json` is synthetic example data. The program caps its file
read at 1 MiB before parsing JSON,
requires a list of uniquely identified orders, validates exact fields and numeric
ranges, groups by category, and emits sorted category totals as JSON. Monetary
amounts use integer cents. Set `THIRSTY_REPORT_INPUT` to select another local
input. Invalid data fails instead of printing an error as a successful report.

Omitting the policy denies the first import under the default posture, despite
the example's Core semantic header. The policy permits the listed operations
only. Changing `THIRSTY_REPORT_INPUT` requires an intentional update to the
permitted read target. `--authority report-reader` is a self-asserted tag for
this local demonstration; authenticated identity requires signed credentials
and hardened configuration. The example's data-validation and policy limits
are not an OS memory sandbox.

## Pathname operations

Import `thirst::path` on the reference or governed Node host. The operations
use the host operating system's pathname rules. Windows and POSIX hosts can
therefore produce different separator or drive text for the same arguments.
Node computes ordinary lexical paths in-process and delegates Windows drive
and share spellings to the reference pathname implementation.

| Function | Behavior |
|---|---|
| `join(first, ...)` | Join pathname components using the host rules. |
| `dirname(path)`, `basename(path)` | Return the directory or final pathname component. |
| `ext(path)` | Return the final extension, including its leading dot when present. |
| `absolute(path)` | Form an absolute pathname using the host working directory. |
| `relative(path[, start])` | Form a pathname relative to `start`, which defaults to the host working directory. |

~~~thirsty
import "thirst::path" as path
drink report = path.join("reports", "annual.json")
pour path.basename(report)
pour path.ext(report)
~~~

Both hosts require an `import thirst::path` grant. The first four functions
can run inside `effects []`. The last two also require `read` authorization.
The target uses the original first argument, such as
`thirst::path.absolute:.` or `thirst::path.relative:reports/annual.json`.
An empty first argument uses the bare function target. Reads are also
subject to any active function effect bound. Node accepts up to 256 inputs
per call and caps the combined UTF-8 arguments and the result at 1 MiB.

These helpers calculate names. File operations still go through the
filesystem broker, including its confined-path and symlink checks.

## Guarded file reads

Save this program as `report.thirsty` and place a UTF-8 file at
`inputs/report.txt` in the working directory.

```thirsty
import "thirst::fs" as files
pour files.read_file("inputs/report.txt", 1048576)
```

In `report.tarl`, allow `import` on `thirst::fs`, `write` on `stdout`, and
`read` on the canonical absolute path of `inputs/report.txt`. Use the exact
canonical path as the read target, with quotes and backslashes escaped for
TARL. Run the reference host with the directory containing the approved input.

```sh
thirsty run report.thirsty --policy report.tarl --path-guard-root inputs
```

Repeat `--path-guard-root` to allow more than one existing directory. When
the path guard applies, the broker authorizes the same canonical path across
all guarded frames. On Linux and Windows, `read_file` then opens that name
through held directory handles, refuses links during the open, and reads the
regular file through its held handle. The example caps the input at 1 MiB.
Concurrent writers can still change the file's contents. Atomic output uses a
held parent directory. Directory creation and removal also use held
filesystem handles.

A mixed-action policy can authorize both guarded reads and operations without
a path. For the reference host, a policy can use the root check directly:

```tarl
when action == "read" and IS_TRUE(within_root) => ALLOW
when action == "import" and target == "thirst::fs" => ALLOW
when action == "write" and target == "stdout" => ALLOW
when true => DENY
```

Run with `--path-guard-root inputs` to bind the host’s root check to the input
directory. `IS_TRUE(field)` matches only a present Boolean true. An absent
field and a Boolean false both return false. Invalid types and conflicting
context representations fail closed. A derived schema marks the field optional
when all its uses are through `IS_TRUE`; a direct reference such as
`within_root == true` makes it required. A policy can also match a canonical
`target` to limit reads to one file. Governed Node accepts the predicate for
its supported Boolean policy fields, such as `authority_authenticated`.

TARL can check coverage, unreachable rules, conflicts, equivalence, and
refinement for standalone policies that use `IS_TRUE` with Boolean and
string conditions. It considers missing, true, false, and wrong-type
fields. Coverage, reachability, and conflicts use contexts accepted by
the derived schema. Comparisons also account for contexts denied during
schema validation. Counterexamples use nested JSON-compatible values.
String tests can compare a field to a literal or test membership in a
literal list. Time-dependent rules, policy composition, and conditions
outside the supported fragment report analysis as unavailable. The same
happens when the number of context classes exceeds the analysis budget.

## Guarded file and directory metadata

Save this example as `metadata.thirsty`. It prints the entry name when
`inputs` contains only `approved.txt`.

```thirsty
import "thirst::fs" as fs
thirsty (fs.exists("inputs/approved.txt")) {
    pour fs.list_dir("inputs")[0]
}
```

With `thirsty run metadata.thirsty --policy metadata.tarl --path-guard-root inputs`,
allow the `thirst::fs` import, `write` on `stdout`, and `read` on the
canonical absolute names of both the directory and the file.

On Linux and Windows, these operations use the approved name through held
handles. The Linux host lists through an open directory descriptor. The
Windows host keeps the directory and its ancestors pinned while listing and
needs OS list access to those directories. `exists` returns false if the
entry is missing or the OS denies opening it. A policy denial still stops
the operation. `list_dir` returns entry names in
filesystem order and does not open the listed children.

The same program runs on governed Node after
`thirsty build metadata.thirsty --target js --policy metadata.tarl` and
`thirsty run-js metadata.js --policy metadata.tarl --authority reporter`.
For Node, use the exact read targets `thirst::fs.exists:inputs/approved.txt`
and `thirst::fs.list_dir:inputs`. A single policy can include the guarded
reference and Node targets. Both hosts still require the import and output
permissions. Declared Node effect bounds also match the exact read targets.

On governed Node, paths are relative to the launch directory. A single
`.` selects that directory. Links encountered during opening are refused.
Each listing is limited to 4,096 entries and 1 MiB of UTF-8 filename bytes.
Exceeding either limit fails the operation with no partial listing.

## Guarded directory creation

With an existing `outputs` directory, save this program as `create.thirsty`.

```thirsty
import "thirst::fs" as fs
fs.mkdir("outputs/reports/daily")
```

Run it with `thirsty run create.thirsty --policy mkdir.tarl --path-guard-root outputs`.
In `mkdir.tarl`, allow the `thirst::fs` import and allow `write` on the
canonical absolute path of `outputs/reports/daily`. If `outputs/reports`
is missing, also allow `write` on its canonical absolute path. Every
active path guard and policy must approve each newly created directory.
The reference host checks all of those permissions before the first
creation. Repeating the call on an existing directory succeeds.

Linux creates each directory relative to a held parent descriptor. Windows
pins the parent directory chain and requires OS list access to those
directories. The host checks for cancellation before each creation.
A cancellation or an OS error during execution can leave earlier,
authorized directories in place.

Run the same program on governed Node after
`thirsty build create.thirsty --target js --policy mkdir.tarl` and launch it
with `thirsty run-js create.js --policy mkdir.tarl --authority reporter`.
Use a forward-slash relative path from the launch directory. Allow the
`thirst::fs` import and `write` on the exact target
`thirst::fs.mkdir:outputs/reports/daily`. If `outputs/reports` is missing,
also allow `write` on `thirst::fs.mkdir:outputs/reports`. Apply the same
target rules to any declared function effect bound. The Node host checks
the requested directory and all missing ancestors before creating any of
them. The call returns `True` when the requested directory exists after
execution. Use an explicit `pour` and a stdout grant to display the result.

## Guarded removal

With a disposable file at `outputs/temporary.txt`, save this program as
`remove.thirsty`.

```thirsty
import "thirst::fs" as fs
fs.remove("outputs/temporary.txt")
```

On the reference host, run
`thirsty run remove.thirsty --policy remove.tarl --path-guard-root outputs`.
Allow the `thirst::fs` import and allow `write` on the canonical absolute
path of `outputs/temporary.txt`.

For governed Node, build with `thirsty build remove.thirsty --policy remove.tarl`
and launch with
`thirsty run-js remove.js --policy remove.tarl --authority cleanup-operator`.
Allow the same import and grant `write` on the exact target
`thirst::fs.remove:outputs/temporary.txt`. Use exact, forward-slash relative
names under the launch directory. A trailing slash is part of the Node
policy target and any declared function effect bound.

Guarded removal accepts a regular file or an empty directory and returns
`False` for an absent name. A trailing slash requires a directory. A regular
file with that qualifier remains intact and the call returns `False`.
Links, nonempty directories, and operator audit storage are refused.
Node also refuses reserved staging names and `.` or `..` path components.
The reference host also uses held names when an audit archive is active,
even without a root guard. It denies removal if the audit configuration
changes during admission, then holds the accepted configuration through
dispatch. With required audit enabled, the TARL decision must be saved
before removal.

On Windows, removal uses the verified entry handle and requires OS list
access on the parent chain. On Linux, the host checks the held entry and
removes its name relative to the held parent directory. The Linux system
call does not follow the final name as a link. A concurrent replacement
at that same name after the final check can change which entry the kernel
removes. The host checks for cancellation before dispatch on both platforms.

## Network operations

Import `thirst::net` with explicit import permission. All operations require
their own `network` capability under the default governance posture; allowing
the import alone is insufficient.

| API | Result / contract |
|---|---|
| `tcp_connect(host, port[, timeout])` | Opens a real connection; returns connected/host/port/handle fields |
| `tcp_listen(port[, host[, backlog[, timeout]]])` | Binds/listens; returns listening/port/handle fields; port 0 selects an available local port |
| `tcp_accept(handle)` | Accepts a peer and returns a distinct connected handle |
| `tcp_send(handle, data)` | Sends text, bytes, or byte integers; returns locally accepted byte count |
| `tcp_receive(handle[, max_bytes])` | Returns data as byte integers, received count, and EOF flag; a read may be shorter than requested |
| `udp_bind(port[, host[, timeout]])` | Binds a datagram receive handle |
| `udp_send(host, port, data[, timeout])` | Sends one datagram; count means local transport acceptance |
| `udp_receive(handle[, max_bytes])` | Receives one datagram with sender address; truncation errors explicitly |
| `close(handle)` | Closes owned resources; false for an already closed/unknown handle |

Numeric IPv4/IPv6 addresses are required. DNS and TLS are not implemented in
this socket namespace. Default bind host is loopback. Default timeout is 10
seconds, configurable above zero through 60 seconds. TCP transfers are limited
to 1 MiB per call; UDP to 65,507 bytes. The module instance permits at most 256
open handles. Close handles explicitly, including failure paths. Per-call
deadlines cover waiting for the handle lock and socket operation; they are not
a total program execution deadline.

TCP is a stream: accumulate complete application frames before decoding UTF-8.
A send receipt does not establish delivery, authorization, or successful
processing by the peer. Loopback tests exercise OS behavior; public network
services were not contacted to establish these results.

Ordinary runs share host-selected operation and response-payload
allowances across their network adapters. An over-budget dispatch stops
before contacting the peer. A response that exceeds the remaining byte
allowance stops before delivery to guest code. See
[cumulative network budgets](EXECUTION_CONTROL.md#cumulative-network-budgets).

## Governed DNS address lookup

Import `thirst::dns` to resolve a DNS name through the host system resolver on
the reference interpreter and governed Node. `lookup(name[, timeout_ms])`
returns a `Reservoir[String]` of unique numeric addresses in deterministic
order, with IPv4 first. The timeout defaults to 5,000 milliseconds and accepts
an Int from 1 through 15,000 milliseconds.

The resolver and the policy use the same lowercase, absolute name with a
trailing dot. Numeric hosts, Unicode spellings, URL authorities, and scoped
addresses are rejected. The host resolver can use operating-system name sources
such as the hosts file. At most 64 addresses are returned.

```thirsty
module lookup: governed
import "thirst::dns" as dns
drink addresses: Reservoir[String] = dns.lookup("localhost")
pour addresses[0]
```

```tarl
when action == "import" and target == "thirst::dns" => ALLOW
when action == "network" and target == "thirst::dns.lookup:localhost." => ALLOW
when action == "write" and target == "stdout" => ALLOW
when true => DENY
```

A function that declares an effect bound must include the same exact lookup
target. A failed lookup raises a recoverable error. A run stop interrupts and
reaps the owned resolver process. Address discovery grants no permission to
connect. A connection or HTTP request still needs its own authorization.

## Governed HTTPS retrieval

Import `thirst::https` to retrieve binary content from a named HTTPS origin
on the reference interpreter and governed Node. `get(url, peer[, timeout_ms[,
max_bytes]])` takes an HTTPS URL and an explicit numeric peer. It returns a
dictionary with `status` as an Int and the complete response `body` as Bytes.
The default request deadline is 5,000 milliseconds and the response limit is
1 MiB. The timeout accepts 1 through 15,000 milliseconds and the response
limit accepts 0 through 1,048,576 bytes.

Both hosts use one canonical TARL `network` target containing the complete URL
and the selected peer. The encoded path and query are sent as written. The
client dials the selected numeric address directly and verifies the URL's host
identity against the TLS certificate. The host's trust store is used by default.
An operator can select a custom CA bundle using `SSL_CERT_FILE` before launching
the runtime. Keep the trust store under operator control.

```thirsty
module download: governed
import "thirst::https" as https
drink response = https.get("https://data.example.org/report", "192.0.2.10")
pour response["status"]
```

```tarl
when action == "import" and target == "thirst::https" => ALLOW
when action == "network" and target == "thirst::https.get:https://data.example.org/report via 192.0.2.10" => ALLOW
when action == "write" and target == "stdout" => ALLOW
when true => DENY
```

Redirects are returned as responses and require a new authorized call to
follow. DNS lookup can supply candidate addresses through its own TARL
permission. TLS, framing, and byte-limit failures raise recoverable errors.
Cancellation and deadlines reap the host worker and abandon the connection.

## Governed HTTPS submission

`thirst::https.post(url, peer, body[, media_type[, timeout_ms[, max_bytes]]])`
sends up to 1 MiB of immutable Bytes to an authenticated HTTPS origin on the
reference interpreter and on governed Node. It returns the response status
and body using the same deadline and response limit as GET. The default media
type is `application/octet-stream`. A supplied media type uses an ASCII
type/subtype without parameters and is normalized to lowercase.

A POST grant binds the complete canonical URL, the selected numeric peer,
the media type and the SHA-256 of the exact bytes. Both hosts derive the same
authorization target. The caller can prepare structured input
with `thirst::json.stringify` and encode it with
`thirst::collections.encode_utf8` before requesting admission.

```thirsty
module submit: governed
import "thirst::https" as https
import "thirst::collections" as collections
drink body: Bytes = collections.encode_utf8("hello")
drink response = https.post("https://data.example.org/submit", "192.0.2.10", body, "text/plain")
pour response["status"]
```

```tarl
when action == "import" and target in ["thirst::https", "thirst::collections"] => ALLOW
when action == "network" and target == "thirst::https.post:https://data.example.org/submit via 192.0.2.10 type text/plain sha256 2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824" => ALLOW
when action == "write" and target == "stdout" => ALLOW
when true => DENY
```

A canceled or timed-out POST can have reached the server before the client
stops. Retrying requires a new authorization and may repeat the server-side
effect. Treat a response as an observation from the peer.

## Governed HTTPS response streams

Use `thirst::https_stream` to process an HTTPS GET body as bounded
`Bytes` chunks. Creating the `Unfold[Bytes]` performs no network
request. Each traversal opens a fresh connection and starts from the
beginning of the response. The URL must name an HTTPS origin, and the
caller must supply the exact numeric peer. Both hosts use the certificate
identity of the URL and send the request only to that peer.

```thirsty
import "thirst::https_stream" as https

drink report: Unfold[Bytes] = https.get(
    "https://app.example/report", "192.0.2.10", 10000, 262144, 4096
)
for chunk in report {
    pour length(chunk)
}
```

`get(url, peer[, timeout_ms, max_bytes, chunk_bytes])` defaults to
5,000 milliseconds, 1 MiB, and 16 KiB chunks. A single timeout of 1 to
15,000 milliseconds covers connecting, reading, and time between pulls.
Each chunk contains up to the requested size, from 1 byte to 64 KiB.
The body limit covers the whole traversal. Each run can hold up to four
active HTTPS streams. Both hosts close the connection on exhaustion, early
exit, a failed read, or run shutdown.

TARL separately admits the module import and an exact network target such
as `thirst::https_stream.get:https://app.example/report via 192.0.2.10`.
The connection requires its own decision. Before a pull and before
returning its bytes or end-of-stream result, the host rechecks the target
under the creator and consumer restrictions. A successful grant for
`thirst::https.get` has its own target spelling.

The stream accepts 2xx responses and reports other statuses as errors.
To inspect a redirect or error response status, use the buffered
`thirst::https.get`. HTTP framing is checked as bytes arrive. A program
can act on a chunk before a later network or framing error is known. The
bytes do not include HTTP chunk framing and need not align with text or
application record boundaries.

## Serialization, SQL, crypto, and locks

- `fs.read_file(path[, max_bytes])` optionally bounds the bytes read before
  strict UTF-8 decoding. Existing unbounded calls retain their contract.
- HTTP `get`/`delete` accept `(url[, timeout[, max_bytes]])`; `post`/`put` accept
  `(url[, data[, timeout[, max_bytes]]])`. Only HTTP(S) is accepted. Embedded
  credentials and automatic redirects are rejected; a redirect destination needs
  its own brokered request. Default timeout is 10 seconds and body limit 1 MiB.
  The timeout is socket inactivity, not a guaranteed DNS or total-request deadline.
  Failures raise rather than returning error strings as successful responses.
- `process.run(argv[, timeout[, max_output_bytes]])` requires a list/tuple of
  argument strings, defaults to 30 seconds/1 MiB, and invokes no implicit shell.
  Windows batch files are rejected because the OS can invoke a shell for them.
  Successful output is UTF-8 text with stderr merged into stdout; nonzero status,
  timeout, or overflow raises. In the reference host the command runs in a
  Windows Job Object or a POSIX process group. A normal exit, failure,
  execution deadline, or operator cancellation triggers cleanup of the owned
  job or group and reaps the direct child. POSIX processes outside the group
  require a separate isolation boundary.
- JSON parsing rejects duplicate object keys and non-finite numbers; JSON output
  requires string object keys and finite numbers. TOML parsing uses `tomllib`;
  the validated serializer rejects unsupported values such as null.
- The [portable YAML subset](#portable-yaml-subset) accepts JSON documents
  and flat scalar mappings. It emits Unicode JSON and applies the same
  execution limits on both hosts.
- SQLite `query(handle, sql[, params])` is read-only under a deny-by-default
  authorizer. `execute(handle, sql[, params])` is a separate write action.
  Neither permits ATTACH/DETACH or extension loading; query also denies PRAGMAs
  and unknown SQL functions. Parameter arrays/dictionaries avoid SQL assembly.
- The portable crypto section below covers hashing, authentication,
  signatures, and the read grants for OS entropy.
- Lock v2 hashes manifest, actual local source, bundled runtime source, and
  Python version. Run `thirsty lock` explicitly after intended changes and use
  `thirsty run --locked source.thirsty`. Legacy locks fail verification. Local
  source and bundled stdlib resolve through v2. Projects with a local package
  catalog use v3, or v4 when the project pins package publisher keys.
  Lockfiles record content integrity relative to the operator's trusted
  manifest and runtime.

### Offline package catalogs

A project can keep versioned packages as individual .thirsty source files
under a dedicated catalog directory. For example, put the line
`drink value: Int = 42` followed by a line feed in
`vendor/counter/1.2.0/main.thirsty`. Then use this catalog in `vendor/catalog.toml`.

~~~toml
[packages.counter."1.2.0"]
source = "counter/1.2.0/main.thirsty"
integrity = "sha256-b20fcb1aba750712ff36e692d7f96b348d1f9de1cabffa8c871ee91cb779fea4"
~~~

The parent project declares its requirements in `thirsty.toml`.

~~~toml
[registry]
catalog = "vendor/catalog.toml"

[dependencies]
counter = { registry = true, version = ">=1.0.0,<2.0.0" }
~~~

Run `thirsty lock`. The resolver chooses one version per package and considers
the transitive requirements in each release's .dependencies table. It
tries newer releases first and backtracks when requirements conflict. A
requirement accepts a stable MAJOR.MINOR.PATCH, *, or a comma-separated set
of comparisons using ==, >, >=, <, and <=. The search has a fixed budget.
The resulting lock records the selected paths, digests, and dependency
edges. Sources for unselected releases stay outside the lock.

~~~thirsty
import "pkg::counter" as counter
pour counter.value
~~~

Use `thirsty run --locked` on the reference host. Use `thirsty build --locked --policy` and `thirsty run-js --locked` for
governed Node. Both hosts authorize import against the selected source's
canonical path in TARL. Output still needs write stdout. Source in the
catalog uses a declared `pkg::` import for another package. Project code can
import a registry package declared in its own manifest.

The locked hosts use the selected local source files and verify their
digests. The catalog is needed to resolve a new lock. Existing locks can
run offline without consulting the catalog.

#### Sign and pin package publishers

A publisher can sign an existing catalog entry after completing its source
digest and dependency declarations. Use a dedicated private artifact-signing
key. Place the printed field in the release table itself, before its
.dependencies table if it has one.

~~~sh
tarl keygen artifact-signer --key-id counter-publisher --out counter-publisher.key
thirsty package-sign vendor/catalog.toml counter 1.2.0 --key-file counter-publisher.key
~~~

The command prints a TOML signature field and leaves the catalog file in
place. It verifies the current source bytes against the entry before signing.
Keep the private key with the publisher. Give consumers the public key over
a channel they already trust.

Consumers add a [registry.trust] table to their own thirsty.toml file. For
each package, use its name as the key and the public key file's 64-character
public_key value as the string value, prefixed with ed25519:. Trust pins come
from the consumer's manifest. Every selected package needs a pin, including
transitive dependencies.

Run thirsty lock to generate version 4. A signature binds the package name,
exact release version, source SHA-256, and dependency constraints. The
consumer selects the path under its vendor directory. An invalid, missing,
or unpinned publisher signature stops locking and leaves the previous lock
in place. Locked execution verifies signatures again from the lock and
manifest, then checks the source bytes and applies normal TARL authorization.
Unsigned catalogs continue to use version 3.

#### Fetch signed sources from an HTTPS mirror

Keep the signed catalog and publisher pins in the consumer project. The
mirror serves package source paths relative to the catalog's directory. For
a catalog at vendor/catalog.toml with a release source
counter/1.2.0/main.thirsty, the command below fetches that source from
https://packages.example.com/thirsty/counter/1.2.0/main.thirsty.

~~~sh
thirsty package-fetch https://packages.example.com/thirsty
thirsty lock
~~~

The consumer selects the HTTPS mirror explicitly. A private mirror can use
an explicit CA file through the --ca-file option. The fetch command verifies
the selected publishers before contacting the mirror, then checks all
downloaded source digests before publishing any file. A response that fails
validation stops before publication. Existing source files must match the
signed digest. Each newly published file is atomic, and a retry can reuse
previously verified files after a storage failure.

Lock creation and locked execution continue to work offline after the fetch.
Distribution of catalog metadata, publisher registration, and automatic key
rotation remain separate work.

### Portable SQLite snapshot queries

Both hosts offer `thirst::sqlite.query_snapshot(image, sql[, parameters])`.
Pass immutable bytes from a standalone SQLite database in rollback format.
Use a closed database or a separately exported backup. A WAL-format main
file and images with incomplete pages are rejected. The snapshot is loaded
into a fresh in-memory connection for each query.

The result is a reservoir of dictionaries keyed by result column name.
Integers retain their full signed 64-bit value. Blobs remain immutable bytes,
and SQL NULL becomes `none`. Use aliases for repeated column names. An empty
query result is an empty reservoir. Bind parameters with a reservoir, a tuple,
or a dictionary with string keys.

The connection permits a single read statement. It blocks writes, attachment,
extensions, guest PRAGMAs, clock and randomness functions, and virtual tables.
The host bounds the database image to 1 MiB, SQL text to 16 KiB, parameter data
to 128 KiB across at most 64 parameters, and results to 1,024 rows, 32 columns,
and 256 KiB of counted result data. The query has a finite SQLite instruction
budget and observes the host's execution checkpoints. A failed or over-limit
query releases no rows. The installed Python runtime needs SQLite deserialization,
table-list and connection controls. [Python SQLite API](https://docs.python.org/3.11/library/sqlite3.html) · [SQLite deserialization](https://www.sqlite.org/c3ref/deserialize.html)

Save this as `ledger-report.thirsty`. Use a local `ledger.sqlite3` with an
`entries(state TEXT, amount INTEGER)` table.

~~~thirsty
import "thirst::sqlite" as db
import "thirst::fs" as fs

glass total(image) effects [] {
    drink sql = "SELECT SUM(amount) AS total FROM entries WHERE state = :state"
    drink rows = db.query_snapshot(image, sql, {"state": "approved"})
    return rows[0].total
}

drink image = fs.read_bytes("ledger.sqlite3", 1048576)
pour total(image)
~~~

Save this as `ledger-report.tarl`.

~~~tarl
when action == "import" and target in ["thirst::sqlite", "thirst::fs"] => ALLOW
when action == "read" and target == "thirst::fs.read_bytes:ledger.sqlite3" => ALLOW
when action == "write" and target == "stdout" => ALLOW
when true => DENY
~~~

~~~text
thirsty run ledger-report.thirsty --policy ledger-report.tarl --authority reviewer
thirsty build ledger-report.thirsty --policy ledger-report.tarl
thirsty run-js ledger-report.js --policy ledger-report.tarl --authority reviewer
~~~

An imported snapshot function operates on the bytes it receives and can run
inside `effects []`. Reading the database file and publishing the report each
require their own grant. The reference host also offers the separate existing
connection API documented above.

### Portable crypto and entropy

The reference and governed Node hosts expose `thirst::crypto`. The
deterministic functions work inside `effects []` after an admitted import.
Data and HMAC keys take immutable `Bytes` or UTF-8 `String` values of at most
1 MiB each. Reading those bytes from a file requires a separate file grant.

| Function | Result and input contract |
|---|---|
| `sha256(data)` | Lowercase hex SHA-256 digest. |
| `hmac(key, data)`, `hmac_sha256(key, data)` | Lowercase hex HMAC-SHA256. The key must be nonempty. |
| `verify_hmac(key, data, mac)` | Boolean. Compares a hexadecimal MAC with the same-length expected digest using constant-time comparison. |
| `sign(data, seed)`, `ed25519_sign(data, seed)` | `ed25519:` followed by a lowercase hex signature. |
| `public_key(seed)` | Lowercase hex Ed25519 public key. |
| `verify(data, signature, public_key)`, `ed25519_verify(data, signature, public_key)` | Boolean. Requires an `ed25519:` signature and returns `false` for malformed key or signature, or a mismatch. Invalid data type or size raises a data error. |
| `random_bytes(count)` | Lowercase hex for 0 to 1,048,576 OS random bytes. Requires `read "thirst::crypto.random_bytes:<count>"`. |
| `uuid4()` | Canonical version 4 UUID text. Requires `read "thirst::crypto.uuid4"`. |

Ed25519 seeds and public keys may be 32 raw bytes or hex text. Verify with a
public key provisioned by the caller's trust process. SHA-256 provides a
digest for comparison. HMAC authenticates to parties that hold the shared key.
The hosts use Python's HMAC primitives and the installed Ed25519 library.
[Python HMAC](https://docs.python.org/3/library/hmac.html) · [Cryptography Ed25519](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/)

Save this as `verify-report.thirsty`. The public key below is for this example.

~~~thirsty
import "thirst::crypto" as crypto
import "thirst::fs" as fs

glass verify_report(data: Bytes, signature: String) -> Bool effects [] {
    drink key = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
    return crypto.ed25519_verify(data, signature, key)
}

drink data = fs.read_bytes("report.bin")
drink signature = fs.read_file("report.sig", 512)
pour verify_report(data, signature)
~~~

With the installed package's Python interpreter, run this fixture generator
in the same directory. Its private seed is public test data.

~~~python
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

data = b"\x00\xff\r\n"
seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
signature = "ed25519:" + Ed25519PrivateKey.from_private_bytes(seed).sign(data).hex()
Path("report.bin").write_bytes(data)
Path("report.sig").write_text(signature, encoding="ascii")
~~~

Save this as `verify-report.tarl`.

~~~tarl
when action == "import" and target in ["thirst::crypto", "thirst::fs"] => ALLOW
when action == "read" and target == "thirst::fs.read_bytes:report.bin" => ALLOW
when action == "read" and target == "thirst::fs.read_file:report.sig" => ALLOW
when action == "write" and target == "stdout" => ALLOW
when true => DENY
~~~

~~~text
thirsty run verify-report.thirsty --policy verify-report.tarl --authority reviewer
thirsty build verify-report.thirsty --policy verify-report.tarl
thirsty run-js verify-report.js --policy verify-report.tarl --authority reviewer
~~~

Both hosts print `True` for the fixture. If you modify `report.bin`, they
print `False`. Removing either file-read rule denies the corresponding read.

### Portable HTTP URL components

Import `thirst::url` to inspect and assemble HTTP request components with
the same rules on the reference and governed Node hosts. The module is
pure. A governed module must still be allowed to import `thirst::url`.

~~~thirsty
import "thirst::url" as url

drink endpoint = url.parse_http("HTTPS://EXAMPLE.NET:00443/jobs/../next?q=%E2%98%83")
pour endpoint["origin"]
pour endpoint["port"] + 1
pour endpoint["request_target"]
pour url.encode_component("north & west")
~~~

`parse_http` returns a dictionary with `scheme`, `host`, `host_kind`, `port`,
`origin`, `path`, `query`, and `request_target`. The port is an Int. The
query is `none` when its delimiter is absent, and an empty string for a
trailing question mark. An empty path becomes `/`. The encoded path and
query retain their case, dot segments, and escapes.

The origin uses a lowercase scheme and host, compresses bracketed IPv6,
and omits the default port. `host_kind` is `dns`, `ipv4`, or `ipv6`.
IPv4-mapped IPv6 uses dotted decimal for its embedded address. The host
value omits the IPv6 brackets and preserves a trailing DNS dot.
Use ASCII DNS labels or a canonical IPv4 literal. Ambiguous numeric hosts,
scoped IPv6 literals, embedded credentials, fragments, raw whitespace,
and malformed escapes are rejected.

`encode_component` encodes UTF-8 bytes as percent escapes except for URI
unreserved characters. `decode_component` accepts unreserved ASCII and
valid percent escapes, requires the decoded bytes to be UTF-8, and treats
plus as a delimiter that must be escaped. These functions operate on one
component at a time. URL text and encoded component text are limited to
8192 bytes. This profile follows the component and origin rules in
[RFC 3986](https://www.rfc-editor.org/rfc/rfc3986) and
[RFC 9110](https://www.rfc-editor.org/rfc/rfc9110).

### Schema-checked JSON input

Use `thirst::json.parse_checked(document, schema)` when a program needs to check an
input record before using it. Both arguments are JSON text. The function returns
the decoded document after checking the entire schema and document. Failure
raises a recoverable data error, with the failed rule and a path when a value
does not match. An undeclared field rejected by a closed object is reported at
the containing object's path.

~~~thirsty
import "thirst::json" as json

drink schema = '{"type":"object","properties":{' +
    '"name":{"type":"string","minLength":1},"count":{"type":"integer","minimum":0}},' +
    '"required":["name","count"],"additionalProperties":false}'
drink input = json.parse_checked('{"name":"inventory","count":4}', schema)
pour json.get(input, "count")
~~~

Use a Boolean schema, a typed object, or an object with at least one
literal, composition or reference keyword. `type` accepts a single name or a list of
distinct alternatives. Structural keywords apply to the declared types.

| Type | Supported keywords |
|---|---|
| `object` | `properties`, `required`, `additionalProperties`, `minProperties`, `maxProperties` |
| `array` | `prefixItems`, `items`, `minItems`, `maxItems`, `uniqueItems`, `contains`, `minContains`, `maxContains` |
| `string` | `minLength`, `maxLength` |
| `integer`, `number` | `minimum`, `maximum` |
| `boolean`, `null` | `type` only |

An omitted `additionalProperties` accepts extra fields. Use `false` to close a
record, or supply a schema to check each extra value. An omitted `items` leaves the array tail
unconstrained by an element schema. Length counts Unicode scalars. An `integer` is a JSON token
decoded into Thirsty-Lang `Int`, so `1` is accepted and `1.0` is decoded as a
floating-point number. `number` accepts both representations.

#### Pin a record version and its unit

Use `const` for an exact value and `enum` for a finite set of accepted values.
The following program accepts only version 2 records in milliseconds or seconds.
It prints `ms`. Give the program permission to import `thirst::json` and write
to stdout.

~~~thirsty
import "thirst::json" as json
drink schema = '{
  "type":"object",
  "required":["version","unit"],
  "properties":{
    "version":{"type":"integer","const":2},
    "unit":{"enum":["ms","s"]}
  },
  "additionalProperties":false
}'
drink record = json.parse_checked('{"version":2,"unit":"ms"}', schema)
pour json.get(record, "unit")
~~~

The two keywords also work without a `type`. If the schema gives several
constraints, all must pass. An enum must be a nonempty array of distinct JSON
values. Objects match by key and value regardless of key order. Arrays match
in order. Keys and strings compare by Unicode scalar sequence. A literal
object is data even if one of its keys is `$ref`.

Boolean values never match numbers. Numerically equal forms such as `1` and
`1.0` match the same literal, so an enum containing both is invalid.
Use `"type":"integer"` for a version that must use an integer token.
Literal comparisons reject a fractional or exponent token if its decimal
value changes when decoded and printed as the shortest round-trip float.
This includes a nonzero value that underflows to zero. Use a JSON string
for identifiers or exact decimals outside that range. Plain parsing and
schemas without literal comparisons retain their existing decoding rules.

#### Validate an ordered batch

Use the first entry for a format version and the rest for step names. This
program prints `accepted` for a version 2 batch that includes a review. As
in the record example, the policy must allow the import and stdout write.

~~~thirsty
import "thirst::json" as json
drink schema = '{
  "type":"array",
  "minItems":2,
  "prefixItems":[{"const":2}],
  "items":{"enum":["build","review","deliver"]},
  "uniqueItems":true,
  "contains":{"const":"review"},
  "minContains":1,
  "maxContains":1
}'
drink batch = json.parse_checked('[2,"build","review"]', schema)
pour "accepted"
~~~

Each schema in `prefixItems` checks the corresponding position if present.
Use a nonempty list of schemas. Require positions with `minItems`. The
`items` schema applies to the remaining entries, so `"items":false`
closes the tail. The header and tail both participate in the other checks.

* `uniqueItems` accepts a Boolean. When true, every entry must be distinct
  using the JSON literal equality and precision rules above. The error
  points to the first repeated position without printing the value.
* `contains` checks every entry against one schema. It counts matches at
  any position. The minimum defaults to one and the maximum is unbounded.
  Use `"minContains":0,"maxContains":0` to forbid any match.
* In this checked subset, count bounds require an adjacent `contains` and
  nonnegative integer tokens. An inverted range is a schema error. Declare
  the array type explicitly, either alone or in a type list.

The work budget includes each prefix, tail and membership schema visit.
Checking uniqueness charges for each entry and its nested values using the
same rates as a literal comparison. Only a schema mismatch counts as a
nonmatch. Precision and work errors abort the parse. The entire batch
must pass before the program receives it. Checking a step name gives
the caller no authority to perform that step.

#### Local definitions and composition

Put reusable schemas in the root `$defs` object. Use `"$ref":"#/$defs/name"`
to apply a definition, alongside any constraints at the same location.
The last path segment uses JSON Pointer escaping (`~0` for a tilde and
`~1` for a slash). URL percent escapes are decoded before pointer escapes.
A definition can refer to one declared later. Recursive definitions may
descend into an object member or array element. A reference cycle that
evaluates the same input location is rejected before document validation.
References resolve inside the supplied schema text. The validator does not
read files or fetch external schemas.

`allOf` requires all schemas in its array to match. `anyOf` requires one or
more, and `oneOf` requires exactly one. Each takes a nonempty array.
`not` succeeds when its single schema fails to match. For example, this
contract permits a nonnegative integer up to 10, or a string of up to
three Unicode scalars.

~~~json
{
  "$defs": {"count": {"type":"integer","minimum":0,"maximum":10}},
  "oneOf": [{"$ref":"#/$defs/count"},{"type":"string","maxLength":3}]
}
~~~

All definitions and branches are checked even if a document would not reach
them. The validator rejects unknown keywords. Validation allows 200,000 work units and
192 levels of descent through data and schemas. Each schema visit and each
literal value or object key inspected costs one unit. Each `required` lookup
and each member inspected for `properties` or `additionalProperties`
counts separately, including on repeated visits through a reference.
The validator skips the member scan when no field has a schema and extra
fields are unrestricted. Strings, field names and numeric tokens cost an
additional unit per full 256 characters. The validator charges schema
constants and enum entries once, then charges the document value each time
it reaches a literal test. A resource-limit failure aborts validation,
including inside `anyOf`, `oneOf` or `not`.

A schema is limited to 64 KiB, depth 32 and 4,096 value nodes. A document is
limited to 1 MiB, depth 64 and 100,000 value nodes. Both reject duplicate
object keys, invalid Unicode scalars and non-finite numbers. Both hosts
use the same validator under the existing `import thirst::json` permission.
The operation can run inside `effects []`.

### JSON result costs

Parsing charges one slot for each array element and two slots for each
object member, plus the UTF-16 length of every decoded string and key.
The root has no enclosing slot. Empty arrays, empty objects, numbers,
booleans and null used alone cost zero result units. Schema checking
charges only the document that passed validation. A rejected document
spends no result units.

~~~thirsty
import "thirst::json" as json
drink cost_data = json.parse_checked('{"k":["a",2]}', '{"type":"object"}')
pour json.stringify(cost_data)
~~~

Allow the JSON import and standard output. At
`--max-total-sequence-units 21` this prints `{"k": ["a", 2]}`.
Parsing costs six units for the key and value slots, two array elements
and two characters. Serialization costs another fifteen, including the
spaces and punctuation. Twenty units stop execution before output.
A supplementary character takes two units when decoded and twelve in
the ASCII JSON escape pair, plus the surrounding quotes when serialized.

Both hosts enforce the portable limits on ordinary JSON input and output
as well as schema-checked documents. Text is limited to 1 MiB, with
100,000 value nodes, a maximum depth of 64 from root depth zero and
4,300 decimal digits per integer. Invalid Unicode scalars are rejected.
These bounds also apply to reference programs that previously used larger
values. The HTTP module uses the same encoder for JSON request bodies.

### Portable YAML subset

Both hosts accept JSON documents and flat YAML mappings with one scalar per
line. Use JSON syntax for nested data. Importing `thirst::yaml` allows
in-memory conversion. The policy must separately allow printing, reading
from a file or writing a replacement.

~~~thirsty
import "thirst::yaml" as y
drink settings = y.parse("workers: 3")
settings["workers"] = 4
pour y.dump(settings)
~~~

This prints `{"workers": 4}`. Parsing the mapping uses nine sequence units
for the key slot, value slot and seven letters. Dumping the result uses 14
more. With `--max-total-sequence-units 23` this example succeeds. With 22,
execution stops before printing, even inside a `spillage` block.

For a flat mapping, start a key with an ASCII letter or underscore and
continue with letters, digits, underscores or hyphens. Separate key and
value with a colon and space. Blank lines and full-line comments are
ignored. Use lowercase `true`, `false`, `null`, the null spelling `~`, finite
JSON numbers or quoted strings. Double a single quote inside a single-quoted
string. Plain words can contain spaces, digits, underscores, dots, slashes
and hyphens after their first letter or underscore. Quote text to preserve
a numeric spelling or a literal such as `"true"`. Repeated keys, nested
block mappings, aliases, anchors, tags and ambiguous scalars raise errors.

`parse` charges one slot per list item and two per mapping entry, plus the
UTF-16 units of all strings and keys. `dump` emits JSON text with literal
Unicode and charges the exact UTF-16 length including escapes and spacing.
For example, dumping `"é"` uses three units and four UTF-8 bytes. Use lists
for arrays and strings for keys. Tuples, dates, non-finite numbers and
cyclic structures are rejected. Repeated references count each time.

Each document is limited to 1 MiB of UTF-8, 100,000 value nodes, 64 levels
below the root and 4,300 decimal digits per integer. Malformed input is
recoverable and spends no result units. Execution steps still count. A
run that exhausts its step or result allowance stops before it can publish
the document.

### Portable TOML configuration

Use `thirst::toml` on the reference or governed Node host to edit a
configuration in memory. A program needs permission to import this module.
Reading a file, writing a replacement and printing a result each require
their own permission.

~~~thirsty
import "thirst::toml" as config
drink settings = config.parse("port = 8080")
settings["port"] = 8081
pour config.dump(settings)
~~~

This prints `port = 8081`. The input table costs six sequence units for a key,
a value and four letters. The emitted document costs eleven more. A run with
`--max-total-sequence-units 16` stops before output. At 17 it succeeds.

`parse(text)` uses Python's `tomllib` on both hosts. It returns a string-keyed
dictionary. Tables, arrays of tables, quoted keys, integers, floating-point
values, Booleans and strings retain their types. Calendar values retain their
local or offset form with microsecond precision. Compare offset datetimes by
instant. A date and its spelling as text are different values. TOML permits
`inf`, `-inf` and `nan`. Calendar values and non-finite numbers cannot be
exported as JSON. Quote a date in the input if a consumer expects text.

`dump(table)` writes scalar entries before child tables. It normalizes spacing
and numeric spelling and omits comments. It rejects cycles, nulls,
non-string keys, tuples and unsupported native values. A repeated child is
serialized at every occurrence. Malformed input and unrepresentable data
can be handled with `spillage`. An exhausted execution budget stops the run.

Each document is limited to 1 MiB of UTF-8 text, 100,000 value nodes, 64
levels below the root and 4,300 decimal digits per integer. These bounds
also apply to reference programs that previously used larger values.
Parsing charges two slots per table entry, one per array element and the
UTF-16 length of keys and string values. Dumping charges the UTF-16 length
of the complete result, including escapes, punctuation and repeated table
paths. Both hosts validate each field before charging its scan steps, then
check the cumulative UTF-8 bytes in keys, string values and integer digits.
Escaping and formatting can still exceed the document limit.
The private Node broker checks the remaining allowance before
returning any result. Package manifests have a separate host interface.

### Portable CSV records

Both hosts provide `thirst::csv` after TARL admits its import.
`csv.parse(text)` returns a list of rows with string fields.
`csv.stringify(rows)` returns text with CRLF record terminators and quotes
fields as needed. Both functions can run inside `effects []` after the import.

The parser accepts comma separators, LF and CRLF between records, one optional
leading UTF-8 BOM, quoted line breaks, and doubled quotes inside quoted fields.
It preserves field text, row width, empty fields and leading zeroes. An empty
document returns no records. A blank line is a record with one empty field.
Headers are ordinary rows. The program selects and validates them. Malformed
quoting, bare CR record separators, NUL and invalid Unicode raise a recoverable
data error. Serialization requires each row to have at least one string field.

Each operation allows up to 1 MiB of CSV text, 16,384 rows, 256 fields per row
and 65,536 fields overall. A parse failure returns no rows. Serialization checks
the complete escaped output, including record terminators, against the byte limit.

Save this program as `sales-report.thirsty`.

~~~thirsty
import "thirst::csv" as csv
import "thirst::fs" as fs

drink rows = csv.parse(fs.read_file("sales.csv", 1048576))
drink report: Reservoir[Reservoir[String]] = [["item", "units"]]
for row in rows[1:] {
    thirsty (length(row) == 3 and row[2] == "approved") {
        push(report, [row[0], row[1]])
    }
}
fs.write_file_atomic("approved.csv", csv.stringify(report))
pour length(report) - 1
~~~

Save this data as `sales.csv`.

~~~csv
item,units,state
"soda, blue",04,approved
water,2,held
~~~

Save this policy as `sales-report.tarl`.

~~~tarl
when action == "import" and target == "thirst::csv" => ALLOW
when action == "import" and target == "thirst::fs" => ALLOW
when action == "read" and target == "thirst::fs.read_file:sales.csv" => ALLOW
when action == "write" and target == "thirst::fs.write_file_atomic:approved.csv" => ALLOW
when action == "write" and target == "stdout" => ALLOW
when true => DENY
~~~

Run these commands from the directory containing the data and program.

~~~text
thirsty run sales-report.thirsty --policy sales-report.tarl --authority reviewer
thirsty build sales-report.thirsty --policy sales-report.tarl
thirsty run-js sales-report.js --policy sales-report.tarl --authority reviewer
~~~

Both runs print `1` and publish `approved.csv` with the header and
`"soda, blue",04`. Removing the publication grant denies the write and
leaves any existing report intact. The CSV functions only process in-memory
values. The file read and atomic publication require their own exact grants.

### CSV result costs

Each decoded row and field costs one sequence unit. The field contents
cost their decoded length in UTF-16 units. Delimiters and surrounding
quotes disappear during parsing. A doubled quote becomes one character.
Serialization charges the exact UTF-16 length of the output, including
commas, added quotes and CRLF. Both operations share the run's allowance.

~~~thirsty
import "thirst::csv" as csv
drink cost_rows = csv.parse(@"a,\u{1F4A7}")
pour size(csv.stringify(cost_rows))
~~~

With the CSV import and standard output allowed, this prints `5` at
`--max-total-sequence-units 12`. Parsing uses six units for one row,
two fields and three units of text. The five characters in the output
use six more units because the water drop occupies two. At eleven units,
execution stops before printing. An empty document costs zero. A blank
line costs two units for the row and its empty field.

### Portable TSCG-B text frames

Both the reference interpreter and governed Node host support `thirst::tscgb`.
Import it through the ordinary TARL import gate. After admission, `encode` and
`decode` can run inside `effects []`. They work on in-memory values.

```thirsty
import "thirst::tscgb" as frames

glass round_trip(message: String) -> String effects [] {
    drink frame = frames.encode(message)
    return frames.decode(frame)
}

pour round_trip(@"water \u{3BB}")
```

With `import thirst::tscgb` and `write stdout` allowed, both hosts print
`water λ`. `encode` produces immutable bytes for one zero-flag version 1 frame
with up to 65,535 bytes of UTF-8 payload. `decode` accepts those bytes or a
list of integer octets. It verifies the exact length, header, CRC32 and
SHA-256 before returning the UTF-8 text. Leading U+FEFF, whitespace and
other valid Unicode scalars are preserved. A truncated frame, trailing
bytes, invalid text or integrity failure raises a data error.

The [shared sequence allowance](EXECUTION_CONTROL.md#total-sequence-results-in-one-run)
counts the complete frame and the decoded text separately. The example
uses 52 bytes for the frame (44 fixed bytes plus eight UTF-8 bytes) and
seven UTF-16 units for the text. With `--max-total-sequence-units 59`
it prints `water λ`. At 58 units decoding stops before output.
An empty text still produces a 44-byte frame. Decoding that frame
costs zero result units. A rejected frame consumes no result units.

CRC32 and SHA-256 detect corruption. Workflows requiring authenticity
still need a separately verified signature.

## Security posture and execution targets

Pure mode blocks mediated external effects through imports, aliases, callbacks,
and cascades. The default governance posture applies policy to mediated effects
regardless of a Core semantic header. Standard-library exports must match an
explicit effect or no-ambient-effect classification; unknown or missing exports
are refused before guest exposure. A computation-only collection helper can
still invoke a callback, whose restrictions remain active. Hardened
mode additionally requires governed execution, authenticated authority, and
Ed25519-signed proofs. Bound signed credentials are revalidated for time and
issuer revocation before effects. Direct construction of `VerifiedAuthority`
remains a trusted Python embedding API, not an untrusted credential parser.

Use `--policy`, `--audit-db`, and `--require-audit` together
when an effect must not occur unless its decision proof was persisted. Failure
to attach/open/write the required archive denies execution. Audits record
authorization decisions, not external-world completion. Retain a trusted
external chain checkpoint to detect historical truncation/rewrite.

Ordinary Node runs accept the same audit options. Select an operator-controlled
SQLite file outside the launch directory. The host initializes it at launch,
and each broker opens the existing file without recreating it. With
`--require-audit`, an unavailable archive or failed append denies the effect.
Without that flag, archive initialization is still checked and subsequent
decision recording is best effort. The reference and Node hosts can append
to the same chain.

```text
thirsty run-js report.js --policy report.tarl --authority reviewer --audit-db ../operator/audit.sqlite3 --require-audit
```

Node's archive records TARL decisions reached by the broker, including stdout
preflight and publication admission. It omits effect payloads and uses the
ordinary Node host's asserted subject. Shield runs select their archive
through [shield-renew](DEFENSIVE_COMPARTMENTS.md#require-shield-audit).

Audited ordinary launches add a `thirsty.launch.v1` binding to each TARL
proof. One `run_id` identifies all decisions from a launch, including
denials. `entry_integrity` hashes the UTF-8 source text after the host's
parser newline normalization. Node also records `artifact_integrity` for
the verified JavaScript bytes it actually sends to the engine. The
`runtime_integrity` digest identifies the installed UTF Python source
and Python implementation/version used by the trusted launcher. Locked
runs record the validated lock fingerprint. These identifiers are supplied
by the launcher and live outside the guest's policy context.

```text
tarl audit verify-chain --db ../operator/audit.sqlite3
tarl audit query --db ../operator/audit.sqlite3 --json
```

The binding participates in the archive hash chain and in any configured
proof signature. Python verifiers can pass `expected_launch` to
`ProofVerifier.verify` and require equality with independently obtained
launch evidence. Existing proofs without a binding stay readable and
retain their original canonical signature bytes. The binding covers the
captured launch inputs. Protect the operator's archive and retain chain
checkpoints separately.

For local `.thirsty` source imports, the archive also records a versioned
`source_import` binding. It contains the SHA-256 digests of the resolved
policy target and the UTF-8 text accepted by the parser. The reference
host first authorizes the read, then authorizes the captured, checked
source before starting the module. Node attaches the compiler's digest
during its import authorization, using the dependency already embedded
in the verified artifact. With `--require-audit`, an unavailable import
proof denies module execution. The same run ID links direct, transitive,
and repeated imports. Python verifiers can require independently obtained
source import evidence with `expected_source_import`. Rebuild Node artifacts
that include local source imports to emit the new evidence.

An import decision documents admission and checked source identity.
Completion of the imported module and foreign dependencies still require
separate evidence.

### Guest source locations for runtime errors

An uncaught ordinary guest error prints its originating source location on
standard error after the message. The location uses a quoted source name and
one-based line and column, for example `at "report.thirsty":2:12`. Local
dependency locations identify the path relative to the entry source directory.
This reports the failing guest expression or statement, including failures
inside called functions. Errors recovered by a guest handler do not print a
location. Terminal governance denials and execution stops retain their own
diagnostics.

The reference host's `--trace` adds the Python traceback. The governed Node
runner uses the locations in the verified compiler output. Older verified
JavaScript artifacts remain executable with their original diagnostics.
Rebuild them to include guest locations.

### Reference source debugger

```text
thirsty run report.thirsty --policy report.tarl --authority operator --debug
```

The reference debugger pauses before the first executable statement. Type
`step` to run that statement and pause at the next one, including inside a
called function. Type `continue` to run to the next breakpoint or completion.

- `break 12` sets a breakpoint in the source currently paused.
- `break library/report.thirsty:12` sets a breakpoint in a local dependency.
  Use dependency paths relative to the entry source directory.
- `breaks` lists breakpoints, and `clear` takes the same location as `break`.
- `where` prints the current source location.
- `quit` stops the run. End of input at a pause stops it as well.

The debugger reads the controlling console and prints its messages on standard
error. Redirected program input remains available to `sip`.
Use `--debug-commands FILE` to load a UTF-8 command script before the run.
Each command occupies one line. Blank lines and lines starting with `#`
are ignored.

Stepping uses normal statement dispatch. Policy decisions and execution
limits still apply. Time spent paused counts toward the run's deadline,
which is checked before the next statement runs.

### Governed Node source debugger

Build the JavaScript artifact with the ordinary build command, then launch it
with the debugger.

```text
thirsty build report.thirsty --target js --policy report.tarl
thirsty run-js report.js --policy report.tarl --authority operator --debug
```

The Node debugger accepts the same commands and source paths as the reference
debugger, including `--debug-commands FILE`. It uses the compiler's statement
locations and requires an artifact matching the current compiler output.
Rebuild an older artifact before debugging it.

The operator connects through a local channel. The debugger leaves the
verified JavaScript bytes intact. The host deadline includes time at a
breakpoint. Quitting ends the paused execution before the next statement can
run. Governed `sip` continues to use the program's standard input.

### Displaying records and functions

```thirsty
struct Row { name: String
count: Int }
glass identify(n: Int) -> Int { return n }
drink row = new Row("water", 4)
pour [row, row]
pour identify
```

With an allowing stdout policy, both ordinary hosts print these two lines.

```text
[Row(name='water', count=4), Row(name='water', count=4)]
<callable>
```

The repeated row spends space twice. Both hosts print `0.000001` as
`1e-06`, which spends six bytes with the final newline. They preserve
`-0.0` and the `.0` on a fixed integral float.
A function value displays as a label.
The output omits the reference environment, function addresses and generated
JavaScript. Use a serialization codec for machine-readable records. The
[stdout budget](EXECUTION_CONTROL.md#formatting-a-record-within-the-remaining-allowance)
covers the complete formatted line. Rebuild ordinary governed JavaScript
and refresh any artifact signatures before running it with this compiler.

### Governed logging

~~~thirsty
import "thirst::log" as log
log.info("ready")
~~~

This policy permits the import and this one message on both hosts.

~~~tarl
when action == "import" and target == "thirst::log" => ALLOW
when action == "write" and target == "thirst::log.info:ready" => ALLOW
when true => DENY
~~~

The result is `[INFO] ready` and a newline. The prefix, message and newline
consume 13 UTF-8 bytes of the shared stdout budget. The four methods
`info`, `warn`, `error` and `debug` return `none` on success. Nontext values
use the bounded display format of `pour`. An empty message
uses the method alone, such as `thirst::log.debug`. A grant for `stdout`
alone cannot authorize a log record. Rebuild governed Node artifacts that
import the module and renew any signatures before use.

### Governed tests

~~~thirsty
import "thirst::test" as checks
checks.assert_eq(2 + 3, 5)
checks.it("ready")
~~~

Save this policy with the program.

~~~tarl
when action == "import" and target == "thirst::test" => ALLOW
when action == "write" and target == "thirst::test.it:ready" => ALLOW
when true => DENY
~~~

The reference and governed Node hosts provide the same six helpers.
Each returns `none` on success.

| Helper | Behavior |
|---|---|
| `assert_eq(a, b)` | Requires equal values under the language comparison rules. |
| `assert_ne(a, b)` | Requires different values under the same rules. |
| `assert_true(value)` | Requires a truthy value. Empty collections fail. |
| `assert_raises(fn, ...args)` | Calls the function once and requires a recoverable error. |
| `describe(name)` | Writes a blank line and a suite heading indented two spaces. |
| `it(name)` | Writes four spaces, a check mark, a space and the test label. |

A comparison between a Boolean and a number raises a type error. A failed
assertion omits operand values from its message. Use `spillage` to handle
a failed assertion. An uncaught failure stops the program with an error.

Pass a callable to `assert_raises`. A non-callable argument is an error in
the test itself. Callback policy denials, execution stops and required
receipt failures propagate out of the helper. The callback keeps both
the caller's and its own restrictions.

Reports use the full target `thirst::test.describe:name` or
`thirst::test.it:name`. For an empty label omit the colon and label.
Each report consumes the shared stdout byte budget including indentation,
the UTF-8 check mark when present and all newlines. A report prints the
label you supply. Place it after the assertions it describes.

### Private output diagnostics

Both hosts check the full message when authorizing log writes and test reports.

If a write is refused, the diagnostic identifies the method and omits
the message and the matched condition. Pure modules also omit the
message from their effect error. The original proof remains available to
the operator. A policy containing private text can put that literal in
the proof's matched condition. Keep policies and proof archives private.

### Stdout receipts

Audited ordinary reference and Node runs record a stdout intent linked to
the exact stored TARL ALLOW proof before writing. Both hosts check
permission before evaluating a `pour` operand and check again at
publication. The verified Node launcher can reuse the
[stdout process](EXECUTION_CONTROL.md#ordinary-node-stdout) within one run.
Each write requires fresh authorization and a separate receipt when audited.
The broker flushes the record directly to stdout. Losing a reply stops the
run without retrying that write. Both hosts journal log records and test
reports with their method-specific targets. Time-bound approvals must
remain live after intent storage. The journal contains identifiers,
timestamps, and status. Output text stays out of it.

```text
tarl audit stdout --db ../operator/audit.sqlite3 --json
```

`flushed` means the host accepted the complete write and its flush
returned successfully. `uncertain` means the write or flush could not be
confirmed and output may already exist. `not_dispatched` means the host
canceled before attempting the write. `unresolved` means the intent has
no terminal record. A crash or a journal failure can leave that state
even after bytes reached stdout. Receiver delivery requires its own
acknowledgment.

With `--require-audit`, failure before the intent is committed denies
publication. Failure to record a required result after a write halts the
run and leaves the intent available for reconciliation. Publication is
never retried by the audit path. Retain the stdout head in a trusted
external checkpoint and compare it with `tarl audit stdout --checkpoint`.
Keep the TARL decision-chain checkpoint as well. Shield stdout retains its
own operator ledger.

### Atomic file publication receipts

Audited reference and Node runs record a file publication intent for
`thirst::fs.write_file_atomic`. Both hosts authorize before staging and
reauthorize the pinned publication after writing and syncing the staged
UTF-8 bytes. The intent binds the stored ALLOW proof to the SHA-256 digest
of the selected destination path. The journal omits the path and payload.
The adapter refuses to publish over the active audit database or its
SQLite sidecar files.

```text
tarl audit file-publications --db ../operator/audit.sqlite3 --json
```

`published` means the host's final link, rename, or replacement call
returned successfully. `not_dispatched` records a stop before that call.
`uncertain` means the system call failed to confirm the publication.
`unresolved` means a persisted intent has no recorded terminal result.
A process stop or a result append failure can leave the last state with
the new bytes already visible. These observations report the host call.
File-system metadata persistence across power loss requires its own
durability guarantee.

With `--require-audit`, an unavailable intent prevents final publication.
If a required terminal result cannot be appended after publication, the
run stops. The audit path does not repeat a publication. The file journal
has its own head for checkpoint comparison using `--checkpoint FILE`.
The stdout and TARL decision heads remain available through their
existing inspection commands. In-place writes, directory operations,
network effects, and foreign calls still require outcome evidence.

`shield` has a [one-use stdout profile](DEFENSIVE_COMPARTMENTS.md) for a standalone governed module on the reference and Node hosts.
`detect`, `defend`, `sanitize`, and `armor` are rejected
until their actual semantics exist. Their names do not provide protection.

The interpreter is the reference target. JS supports checked scalar/collection
expressions, simple declarations/assignments/returns and directly declared
functions. Governed Node also supports `thirsty` branches, `for` and
`refill` loops, `throw`, `spillage` handlers and `cleanup` finalizers. The `for` loop iterates list elements,
Unicode code points in a string, and dictionary keys in insertion order. A
dictionary may change existing values during iteration. Adding a key raises
an error on the next advance. Branch and loop bodies have lexical scope,
and a shadowing initializer reads the enclosing binding. Without an explicit
`return`, a function yields the value of its final statement. A branch with
no selected body and a loop with no iterations yield `none`.

Both hosts let `spillage { ... } error (failure) { ... }` recover from
ordinary errors. A `throw` passes its original value to the handler.
Ordinary host exceptions remain opaque error values with host-specific text.
The handler runs under the same authority as the body. A `cleanup` block
runs its `finally` body after normal completion, a return, or an ordinary
fault. The finalizer's expression value leaves the body's implicit result
intact. Declared return contracts are checked after finalizers, so a
return contract failure is visible to the caller's handler. Policy denials
and execution stops bypass handlers and guest
finalizers. Node broker setup and protocol failures also terminate the run.
Previously completed effects retain their outcomes.

Ordinary governed Node runs share a step budget, call-depth limit, and
elapsed-time deadline across the program and its policy subprocesses. The
defaults are 1,000,000 steps, 64 nested calls, and 30 seconds. The host can
override them at launch. Each `pour` checks policy before evaluating the
output expression. See [Node execution limits](EXECUTION_CONTROL.md#governed-node-execution-limits)
for the units and the effect boundary.

Governed Node accepts top-level imports of `thirst::json`,
`thirst::collections`, `thirst::fs` and `thirst::env`. Each import requires
an `import` grant for its exact namespace. JSON provides `parse`,
`parse_checked`, `stringify`, `get` and `set`. Parsing and
rendering use the reference JSON codec through a private pipe and retain large
integers, float identity and object key order. JSON text is limited to 1 MiB,
with a value limit of 100,000 nodes and 64 levels of nesting. The private JSON
transport is capped at 16 MiB. Values that exceed that budget are refused before
the host builds the request, and the receiver bounds its read before decoding.
Integers retain up to 4,300 decimal digits.

Governed Node provides all 26 functions in the collection library.
Callbacks run under the active effect bounds and policy. Collection
transforms and sorting take a shallow snapshot before invoking callbacks.
Both hosts accept the same
portable immutable keys for dictionary construction, grouping, copies and
merges. The builtins include `length`, `size` and typed list `push`. Dot
notation reads string fields. Use subscripts for other keys.

The collections namespace also provides `tuple`, `bytes`, `to_list`,
`encode_utf8` and `decode_utf8` on both hosts. A tuple copies the outer
structure while retaining references to its elements. Bytes accept exact
integers from 0 through 255. Indexed reads from bytes return integers.
Both kinds support iteration, length, slicing, equality, ordering,
concatenation and repetition. They reject indexed assignment. Tuple members
can still hold mutable values under their original contracts. JSON renders
tuples as arrays and refuses bytes. UTF-8 decoding rejects malformed input
and preserves a leading byte order mark.

`Tuple[T]` checks an immutable tuple and each element against `T` on the
reference and governed Node hosts. Use `Tuple` or `Tuple[Any]` to require the
tuple representation with unrestricted members. A declaration, parameter,
return, or field may annotate a tuple, including inside another checked
collection. Validation follows nested mutable values without copying them, so
writes through aliases obey the nested contract too.

A tuple annotation with two or more types fixes the length and checks each
position. It supports up to 64 positions. For example, `Tuple[Int, String]`
checks exactly two members and makes `row[0]` an `Int` and `row[-1]` a
`String`. Dynamic indices retain the possible element types. The checker
retains the positions of statically known slices, concatenations, and
repetitions when the result fits the positional annotation. The runtime
continues to apply the ordinary tuple operation limits.

~~~thirsty
import "thirst::collections" as collections

type Entry = Tuple[Int, String]

glass reorder(entry: Entry) -> Tuple[String, Int] effects [] {
    return entry[::-1]
}

drink entry: Entry = collections.tuple([7, "ready"])
drink reordered: Tuple[String, Int] = reorder(entry)
~~~

`Bytes` is a type annotation on the reference and governed Node hosts.
Use it for variables, parameters, returns, struct fields, and nested types
such as `Reservoir[Bytes]`. An annotation checks values supplied through
`Any` at the binding boundary. A String, tuple, or reservoir requires an
explicit conversion such as `collections.encode_utf8` or `collections.bytes`.
Indexing and iteration produce `Int`. Slicing, concatenation, and repetition
preserve `Bytes`. Assignment to an index is rejected.

~~~thirsty
import "thirst::collections" as collections

glass first_two(data: Bytes) -> Bytes effects [] {
    return data[:2]
}

drink packet: Bytes = collections.bytes([0, 255, 1])
drink header: Bytes = first_two(packet)
pour header[1]
~~~

Repeat a String or Reservoir with `sequence * count` or `count * sequence`.
The count must be an Int, and the result keeps the sequence type. Zero and
negative counts give an empty sequence. Repeated lists allocate fresh outer
slots that still share their original element references. Native tuples
and bytes support the same operation.

Both hosts check repeat counts against the host's signed index range and
limit the result to 1,000,000 items or UTF-16 code units before allocation.
Repetition, concatenation, reservoir combination and slices share a run-wide
[sequence allowance](EXECUTION_CONTROL.md#total-sequence-results-in-one-run).
Use `--max-total-sequence-units` to set it. Exhaustion stops the run before
the next result is copied.
Node also caps tuple and bytes construction at 1,000,000 items. Copying and
codec work consume the Node execution step budget.

Node provides `thirst::fs.read_file(path, max_bytes)` and
`thirst::env.get(key, fallback)`. Reads require exact TARL targets such as
`thirst::fs.read_file:inputs/orders.json` and `thirst::env.get:THIRSTY_REPORT_INPUT`.
The build manifest records these read families through `target_prefix`.
File inputs are regular UTF-8 files beneath the host's working directory.
Use a forward-slash relative path. The read limit defaults to 1 MiB and can
be lowered. The host opens components from held directory handles, refusing
symlinks on Linux and reparse points on Windows. The host's working directory
is trusted. Linux holds directory objects even when their visible names
change, and reads the same file object it inspected. The input file owner
controls the contents and the directory layout.

Environment lookup accepts a portable variable name and a text fallback,
which defaults to the empty string. Internal `THIRSTY_JS_` names are reserved.
Input replies stay in the private broker pipe. Printing separately requires
`write stdout`. Node builds that import an input namespace report failures
without guest-supplied diagnostic text. Reads fail in a pure module.

### Pipes and pipelines

The reference interpreter and governed Node support `value | stage` and
`value -> stage`. Each evaluates the left operand, then the right operand,
once. A callable stage receives the left value as one positional argument.
Defaults, typed arguments, effect bounds, and TARL admission follow the
ordinary call rules.

```thirsty
glass twice(n: Int) -> Int effects [] { return n * 2 }
glass add(n: Int, step: Int = 3) -> Int effects [] { return n + step }
pour (7 | twice | add)
pour ((2 + 3) -> twice)
```

This prints `17` and `10`. If the stage is a noncallable value, `|` returns
the left value and `->` returns the right value. Chains of the same operator
group left-to-right. The arrow binds tighter than binary arithmetic and `|` binds
more loosely than Boolean operators. Use parentheses to group mixed operators
and right-hand pipelines. The formatter preserves those groups.

### Combine operators

Both the reference interpreter and governed Node support `^` and `||`.
They evaluate both operands, once, from left to right.

- Two Boolean values produce a conjunction with `^` or a disjunction with
  `||`. Use `and` or `or` when you need short-circuit evaluation.
- Two dictionaries produce a fresh dictionary. The right value wins on a
  duplicate key, and that key keeps its original position.
- Two reservoirs produce a fresh reservoir with the left elements followed
  by the right elements.

Collection copies are shallow. Nested mutable values stay shared and retain
their existing contracts. Each copied item consumes an execution step, including
an entry that replaces an earlier key. A mixed pair or unsupported dynamic
operand raises a type error. Equal keys retain their first representation.

```thirsty
drink defaults = {"timeout": 2, "retries": 1}
drink overrides = {"timeout": 7}
drink options = defaults || overrides
pour options.timeout
```

This prints `7`.

### Guarded expressions

`thirst value quench condition` evaluates the condition once. When it is
true, both the reference interpreter and governed Node evaluate the value.
When it is false, they return `none` and skip the value entirely. Conditions
with a known type must be `Bool`. Dynamic `Any` conditions use the host's
ordinary truth test.

```thirsty
glass next_count(maybe: Quenched[Int]) {
    drink count = condense maybe
    return thirst count + 1 quench count != none
}

pour next_count(quenched(4))
pour next_count(quenched())
```

This prints `5` and `None`. The checker uses stable true-path facts inside
the value expression. A variable condition produces an optional result.
Literal `true` preserves the value type, and literal `false` yields `none`.
Both subexpressions are checked. Parenthesize a guard used as a pipe operand
or subscript receiver so the enclosing operation stays outside the condition.

A value evaluated on the true path still follows the ordinary call, execution
budget, and TARL authority rules.

### Awaited cascades

`cascade expression` completes the expression before execution continues. It
yields the completed value in an expression or as the last statement of a
function with an implicit result.

```thirsty
glass double(value: Int) -> Int { return value * 2 }
glass completed(value: Int) { cascade double(value) }
pour (cascade completed(4))
```

On both hosts, a cascade call evaluates the callee followed by supplied
arguments in source order, once each. The call uses the ordinary checks for
named and default arguments, effect bounds, and policy, and shares the
run's call-depth limit. The reference host uses an executor worker for the
outer cascade. Governed Node completes the call on its current execution
stack.

### Named arguments

Supply a named argument as `parameter: expression`. Positional arguments
come first. Named arguments can then appear in any order. Supply a value
for each required parameter and at most one value for any parameter.

```thirsty
glass label(prefix: String, item: String) -> String {
    return prefix + item
}

pour label(item: "daily", prefix: "report: ")
pour label("report: ", item: "weekly")
```

On both hosts, the callee and supplied expressions evaluate once in source
order. Binding reorders their values into the declared parameter order
before the function body, contract predicates, or constructor initialization
runs. Misspelled, duplicate, and missing bindings fail before entry. Known
callable types carry their parameter names through aliases and callable
alternatives. A call through `Any` checks the actual signature at runtime.

Named arguments work on named and anonymous functions and struct
constructors, including aliases and imports on both hosts. Morph functions also accept named
arguments on both hosts. The reference host supports named arguments for bound
fountain methods and fountains with a single initializer. A bound receiver is supplied by the
host. It takes no argument name. Both hosts apply the same binding rules to
`cascade` calls.

Built-in and foreign functions keep positional signatures. Standalone JS
and LLVM builds reject named calls.


### Parameter defaults

A trailing parameter can declare a default with `= expression`. Required
parameters come first. A call can omit trailing positional parameters or use
named arguments to skip a parameter with a default.

```thirsty
drink bonus = 4

glass total(units: Int, adjustment: Int = units + bonus,
            factor: Int = 2) -> Int {
    return adjustment * factor
}

pour total(3)
pour total(units: 3, factor: 5)
```

The callee and supplied expressions evaluate once in source order. After
checking the argument bindings, the host evaluates each omitted default
once in declaration order. A default can read earlier parameters and names
from the defining scope. An explicit `none` is supplied data. A list or
dictionary literal used as a default creates a fresh outer value for each
omission. References to existing values retain their identities.

Defaults are data expressions such as literals, reads, arithmetic, and
collection construction. Calls and assignments are rejected inside a default.
The host checks the assembled arguments before entering the body or contract
predicates. Named functions, anonymous functions, and morphs support defaults on
both hosts. The reference host also supports defaults in fountain methods.
Constructor parameter defaults
are resolved before the receiver and field initializers are available.

Reference and governed Node support these rules. Standalone JavaScript and
LLVM reject parameter defaults during build validation. Governed build
manifests list parameters that have defaults.


### Named transforms with `morph`

A `morph` declares a named transform. It can return explicitly or produce the
value of its final statement.

```thirsty
morph adjust(value: Int, step: Int = 2) {
    value + step
}
pour adjust(value: 5)
```

The reference and governed Node hosts check typed arguments before the body
runs. Morphs can be recursive, exported from local source modules, or defined
inside functions and returned as closures. They use the ordinary call path
and retain the active execution restrictions of their callers and defining
scopes. The build manifest describes each morph's parameters and defaults and
attributes directly visible effect sites in its body.

### Nested named functions

The reference and governed Node hosts support ordinary `glass` declarations
inside functions, branches, loops, and recovery blocks. A nested function
retains access to its defining bindings after the enclosing call or block
ends. It sees subsequent writes to a captured mutable binding. Each call to
the enclosing function and each iteration creates its own set of bindings.

```thirsty
glass counter(start: Int) {
    drink mut count = start
    glass advance(step: Int = 1) -> Int {
        count = count + step
        return count
    }
    return advance
}
drink next = counter(5)
pour next()
pour next(step: 2)
```

This prints `6` and `8`. A nested function can call itself, accept named and
defaulted arguments, and carry its declared collection contracts. If a later
declaration could change which binding a captured name denotes, the checker
reports `E013`. The function can retain an explicitly passed value instead.
Build proof manifests include the source span and any declared effect bound
for each nested named function. Standalone JavaScript supports module-scope
named functions.

### Anonymous functions

A `glass(parameters) { ... }` expression produces a callable value on the
reference and governed Node hosts. You can pass it directly as a callback,
store it in a collection, or return it from another function.

```thirsty
import "thirst::collections" as col
drink adjustment = 3
drink totals = col.map(
    glass(amount: Int) -> Int { return amount + adjustment },
    [2, 4]
)
pour totals
```

The example prints `[5, 7]` when policy permits the collections import
and stdout. The checker uses the declared parameter and return types.
The hosts check the assembled typed arguments before entering the lambda
body and check its typed result after the body and finalizers run.
An omitted annotation leaves that boundary gradual. A lambda retains its
defining bindings, strict mode, and the active effect limits. Primitive annotations accept spellings such
as `Int` and `int`. A visible nominal type in the defining scope takes
priority when it has the same name.

For an unannotated result, the checker uses reachable explicit returns and
the body's final statement when control reaches the end. For example,
`glass(amount: Int) { amount + 1 }` produces an `Int` when called. A branch
that can return `none` contributes `Void`. A cleanup that always returns
supplies the result and supersedes returns from the protected body. A result
that depends on an unknown argument or an unresolved recursive call can still
be `Any`.

Calling a lambda expression immediately gives the checker the types of its
actual arguments. For example, `(glass(amount) { return amount })(42)` has
result type `Int`. Named arguments supply the type of their matching parameter.
An omitted parameter uses the type of its default, which can read earlier
parameters. The same rule applies in a direct pipeline stage or in a cascaded
call. A lambda stored before invocation keeps gradual typing for parameters
without annotations. Explicit parameter annotations still apply.

Use a declared result when a lambda must satisfy a runtime `Callable`
contract with a concrete result type. The inferred result is used to check
source expressions and calls.

A lambda assigned directly to a variable can recurse through that binding.
In a compound initializer, a closure that reads the binding being installed
receives `E013` because it could run on either side of initialization.
Proof manifests identify anonymous functions by the name `<lambda>`
and their source span.

### Optional values

`Quenched[T]` is a mutable wrapper for a payload of type `T` or `none`.
Construct it with `quenched(value)`. Both `quenched()` and
`quenched(none)` construct an empty wrapper. The reference and governed
Node hosts support the same syntax and checked bindings.

```thirsty
drink count: Quenched[Int] = quenched()
thirsty ((condense count) == none) { pour "count pending" }
count.value = 0
pour condense count
count["value"] = none
```

Use `condense wrapper`, `wrapper.value`, or `wrapper["value"]` to read
the payload. A typed read may yield `none`. A zero, false, or empty text
payload is still present. Compare with `== none` or `!= none` to test
for absence or presence. The `type` field is text metadata, and the
binding's annotation determines the payload contract.

At a binding, argument, or return annotated `Quenched[T]`, the runtime
requires a dictionary with exactly a string `type` field and a `value`
field containing `none` or a valid `T`. This includes an ordinary dictionary
passed through `Any`. The contract follows the same object through aliases.
It guards updates to both fields and keeps nested mutable payloads checked.
Clearing the payload by assigning `none` keeps the wrapper's contract.
An invalid replacement leaves the original payload in place.

Constructing and reading the wrapper requires no ambient effect. Computing
the payload or using it afterward still follows the applicable function
effect bounds and TARL checks.

### Recoverable results

`Result[T, E]` contains either a success payload of type `T` or a
recoverable failure payload of type `E`. Use the contextual constructors
`result ok(value)` and `result err(value)` on the reference and governed
Node hosts.

```thirsty
glass estimate(units: Int) -> Result[Int, String] effects [] {
    thirsty (units > 0) { return result ok(units * 3) }
    return result err("quantity must be positive")
}

drink response = estimate(0)
thirsty (response.is_ok) {
    pour response.unwrap()
} hydrated {
    pour response.unwrap_error()
}
```

Inspect `is_ok` or `is_err` to choose a branch. `unwrap()` returns the
success payload and `unwrap_error()` returns the failure payload. Calling
either on the opposite variant raises an ordinary runtime error.
The `value` and `error` fields provide optional reads. An inactive field
is `none`. A payload can itself be `none` when its type permits it, so use
the variant flags to identify the outcome. Equality compares the variant
and its payload.

Result fields are read-only. At an annotated binding, argument, return, or
record field, the runtime checks the intrinsic variant and the payload type
for that variant. Mutable payloads keep their identities. A bound collection
payload carries its writable constraints through aliases, and a rejected
validation leaves the reachable values and contracts intact. Node uses
the payload annotation types supported by its governed compiler.

A constructor evaluates its payload once. A policy denial or execution stop
while evaluating it still terminates the run. Treat an `err` variant as data
from ordinary application logic. For governed function proofs on the reference
host, the native value projection records the intrinsic result kind, variant,
and bounded payload.


### Runtime type tests

`value is Type` evaluates one operand and returns a Boolean on the reference
interpreter and governed Node. A successful test can refine an immutable
binding, including one declared `Any`. A failed test can remove matching
alternatives from a known choice. Facts follow the same branches, early
returns, and short-circuit paths as the other narrowing rules.

```thirsty
glass label(input: Any) -> String {
    thirsty (input is String and input != "") {
        return input + "!"
    }
    return "unlabeled"
}
```

Supported targets are `Any`, `Bool`, `Bytes`, `Decimal`, `Float`, `Int`, `Range`,
`String`, `Void`, and declared enums, structs, interfaces, and fountains. A type alias can
resolve to any supported target. An integer satisfies a `Float` test under
the existing numeric widening rule. Boolean values have their own native
representation. `Void` tests for `none`. Nominal tests compare the initialized
declaration identity, including across source imports. For a fountain, an
instance satisfies a test against the declaration that created it. Testing an
uninitialized fountain declaration raises a runtime error.

The test leaves writable contracts and the value itself untouched.
An effect-free parameter default can test the type of an earlier argument.
Typed collections, `Result`, `Quenched`, `Callable`, and other generic
wrappers are outside this test contract. Ordinary evaluation of the operand
still follows its declared effect bounds and policy. The standalone JS and
LLVM targets reject this construct.

### Type narrowing in branches

A check against `none` can narrow a known optional value held by an
immutable binding. The checker uses the narrower type in the corresponding
`thirsty` branch, `hydrated` branch, or `refill` loop body. It also uses the
facts established by the left side of `and` or `or` while checking the
right side.

```thirsty
glass score(input: Quenched[Int]) -> Int {
    drink amount = condense input
    thirsty (amount != none and amount > 0) {
        return amount + 1
    }
    return 0
}

pour score(quenched(7))
```

Checking `is_ok` or `is_err` on a known Result held by an immutable binding
narrows the payload reads. A successful Result can expose its declared
`value` type in the success branch. A failed Result can expose its declared
`error` type in the failure branch. `not` and comparisons of these flags
with Boolean literals select the corresponding branch facts.

The checker also carries a fact forward when every path reaching the next
statement establishes it. A branch that returns or throws cannot reach
that statement. An early return can handle a failed Result before the
function reads its success payload.

```thirsty
glass accepted(report: Result[Int, String]) -> Int {
    thirsty (report.is_err) { return 0 }
    return report.value
}

pour accepted(result ok(8))
```

If both branches can continue, the checker keeps facts they have in
common about the same binding. Facts about a variable declared within a
branch end with that branch. A loop body can establish facts for later
statements in the same iteration. The checker assumes the loop can be
skipped when checking code after it. Recovery and cleanup blocks do
their own checking without supplying new facts to the enclosing block.

A compound condition carries only the facts guaranteed on every route to
the selected branch. A local declaration that shadows the checked name
has its own type. Mutable variables and repeated reads such as `condense cell`
keep their existing types. An absence check alone leaves `Any` gradual. Use
an immutable local to capture a value from a mutable container before checking it.

Guard facts stay in the current execution scope. A function or initializer
can run later, when a captured name resolves to a different binding. The
checker reports `E013` if a later declaration in an enclosing scope could
change such a capture. A governed function's implicit exit-time `result`
binding counts as a later declaration. The same check applies to type names
resolved when a callable runs or a field contract is enforced. Pass the
narrowed value as an explicit, typed argument when a nested function needs
it. Fountain code uses `this.field` for fields and ordinary lexical lookup
for bare names.

The reference and governed Node hosts share these checker rules. Runtime
evaluation order, short-circuit behavior, and effect authorization follow
their existing rules.

### Definite assignment

In Core and ordinary governed execution, a `drink` declaration without an
initializer starts at `none`. A mutable typed binding has an optional read
type until every path reaching that read has successfully assigned it.
An immutable declaration without an initializer reads as `none`.
The annotation remains the type required for writes.

```thirsty
glass delivery_days(express: Bool) -> Int {
    drink mut days: Int
    thirsty (express) { days = 1 } hydrated { days = 3 }
    return days
}

pour delivery_days(true)
pour delivery_days(false)
```

Branches ending in a return or uncaught throw leave the join. A recovered
throw can continue through its handler. The checker starts a handler or
finalizer with the facts known before entering the protected body, since
execution can fail before a write. A write in the finalizer counts on normal
continuation. The checker assumes loops can be skipped. A nested function's
body establishes assignments for its own reads. The enclosing code can
establish its own assignment or check an immutable snapshot for `none`.

### Checking initializers and captured writes

The reference and governed Node hosts apply a binding's declared type to
its initializer and later writes. This includes a write from a function
that captures a mutable binding. The host evaluates the input once before
checking its type. A rejected value leaves the previous binding in place.
Any effects from evaluating the input have already occurred.

```thirsty
drink mut limit: Int = 5
glass change(value: Any) {
    limit = value
}
spillage { change("wrong") } error { pour "rejected" }
pour limit
change(8)
pour limit
```

The program prints `rejected`, `5` and `8`. The `Any` parameter accepts the
string, then the assignment to `limit` fails. The handler runs and the
previous integer is still available. The next call supplies an integer and
changes the binding. The same check applies to nominal values. Two structs
with identical fields still have distinct declaration identities.

In strict mode, each declaration requires an initializer. On the reference host, a successful
`sip` into a mutable String binding establishes its assignment after the
host admits the stdin read.

### Resolving type annotations

In local development, explicit annotations must name a built-in type, a
declared enum or struct, or an immutable alias with a known constructor.
This applies to nested types such as `Reservoir[Row]`. An unknown name or
unrecognized generic constructor produces diagnostic `E026` on the
declaration. Use explicit `Any` for a value whose type is determined at runtime.
A built-in wrapper with omitted arguments uses its existing `Any` defaults.
For example, bare `Reservoir` means `Reservoir[Any]`.

```thirsty
glass first(rows: Reservoir[Row]) -> Row {
    return rows[0]
}

struct Row { value: Int }
pour first([Row(42)]).value
```

A function signature can refer to a top-level nominal declaration that comes
later. Initialize that declaration before any reference-host call that needs
its runtime identity. The reference host reports a type error if a pending
declaration shadows a built-in name and a contract checks it too early.

The reference loader checks each local source import after policy and lock
checks and before evaluating the imported body. Governed Node checks local
dependencies when constructing or validating the artifact. Both loaders
report the dependency and unresolved name.

### Function type contracts

The reference interpreter and governed Node check declared parameter and
return types on named and anonymous functions, including calls through
`Any`. Supported annotations include scalar types, resolved struct and enum
types, and the hosts' supported collection types. Omitted annotations keep
their gradual behavior.

```thirsty
glass add(value: Int, step: Int = 1) -> Int {
    return value + step
}

drink calculate: Any = add
pour calculate(value: 2, step: 3)
spillage {
    calculate(value: "two")
} error {
    pour "invalid value"
}
```

Named and default arguments are assembled before entry checks. If a type
check fails, the body is skipped and no collection contracts from that
argument batch take effect. Explicit and implicit results are checked after
finalizers. A `Void` return type requires `none`; a bare `return` supplies it.
An ordinary type error can be caught with `spillage`.

Both hosts check typed morph arguments. The reference interpreter also checks
fountain method and initializer arguments and fountain method returns. Constructor arguments
are checked as a batch before any field initializers run. Governed functions
on the reference host check arguments before entry predicates and results
before exit predicates. Rebuild existing governed JavaScript artifacts with
the current compiler when using these checks.

### Function effect bounds

In local development, declare the effects a function may request with
`effects [...]`. The clause comes after the return type or parameter list and
before any contract predicates.

```thirsty
glass publish(message: String) effects [write "stdout"] {
    pour message
}

glass render(value) effects [] {
    return "report ready"
}

publish(render(1))
```

Each entry names an action and an exact logical target. Supported action
names are import, read, write, execute, and network. For example,
`"thirst::fs.write_file_atomic:reports/daily.txt"` names a single file output
target. A bound accepts at most 32 distinct pairs. An empty list permits
computation with no governed effects. Omitting the clause adds no bound
of its own.

A call applies the intersection of the active caller bounds and the
callable's bound. Aliases, recursion, module exports, and callbacks keep
the restriction. Both hosts retain the active restrictions when they create
a nested named function. Calling it later, including from another source
module, intersects those restrictions with the active caller's restrictions.
The reference host applies the same effect boundary to contract predicates.
Imports inside functions are available on the reference host. An effect
bound for a bundled import uses its exact namespace. For local source
imports the reference host uses the resolved absolute file path as the
target, as it does for import policy checks.

The checker rejects directly visible effects such as `write stdout`
outside the function's bound. Both hosts check actual effect requests,
including those made through a callback. A denied request terminates the
run. An effect inside the bound must still pass the applicable TARL and
authority checks. Build proof manifests record the declared pairs in
`effect_bound`. Standalone JavaScript and LLVM builds reject this clause.

### Splitting text into fields

Use `split(value)` to separate words. Leading and trailing whitespace
is ignored and each run of whitespace separates two words. Passing
`none` as the separator has the same meaning. Supply a nonempty string
to split on that exact sequence and retain empty fields.

~~~thirsty
import "thirst::text" as text
drink words: Reservoir[String] = split("  north   west  ")
drink fields = split("a::b::", "::")
pour words
pour fields
pour text.join(fields, "/")
pour text.replace("red red", "red", "blue", 1)
~~~

This prints `['north', 'west']`, `['a', 'b', '']`, `a/b/` and `blue red`.
The builtin requires no import. For compatibility with the original
builtin, its whitespace set includes Unicode White_Space and the four
control characters U+001C through U+001F. The module's `trim` uses only
White_Space. Use `text.split` with a literal separator and a count to
limit how many matches are consumed.

### Literal Unicode text tools

On the reference and governed Node hosts, import `"thirst::text"` for
portable operations on strings. Comparisons use exact Unicode scalar
sequences. Use `normalize` explicitly when an application needs a standard
normalization form.

```thirsty
import "thirst::text" as text

glass display_row(raw: String) -> String effects [] {
    drink fields = text.split(text.trim(raw), "|")
    return text.join(fields, " / ")
}

pour display_row("\talpha|café|beta\t")
```

| Function | Behavior |
|---|---|
| `split(value, separator[, count])` | Split on a nonempty literal separator. Preserve empty fields, including trailing ones. A count limits the number of splits. |
| `join(parts, separator)` | Join a list of strings with the separator. The separator may be empty. |
| `replace(value, needle, replacement[, count])` | Replace non-overlapping occurrences of a nonempty literal needle from left to right. Replacement text is copied literally. |
| `find(value, needle)` | Return the first zero-based Unicode scalar index, or `-1` if absent. The empty needle matches at index zero. |
| `starts_with(value, prefix)` and `ends_with(value, suffix)` | Return a Boolean for an exact prefix or suffix. An empty prefix or suffix always matches. |
| `trim(value)` | Remove Unicode 17.0 White_Space scalars from the two ends of a string. Preserve internal spacing and the byte order mark (U+FEFF). |
| `normalize(value[, form])` | Convert to NFC (the default), NFD, NFKC, or NFKD. Form names are case-sensitive. |

A supplied count must be an Int from 0 to 1,048,576. Omit it to request all
matches within the resource limits. Each text argument and result is limited
to 1 MiB of UTF-8 and must consist of valid Unicode scalars. Split, join, and
replace process at most 65,536 pieces. Both hosts charge input validation
and piece processing for these operations and apply the
[total sequence allowance](EXECUTION_CONTROL.md#total-sequence-results-in-one-run)
to their results. The same limits apply to builtin `split`.

Importing the namespace requires TARL admission for `import thirst::text`.
Subsequent text operations use no ambient resources and can run inside
`effects []`. A text result sent to stdout still requires `write stdout`.

Normalization uses the Python supervisor's Unicode database on both hosts.
Node requests normalization over its private data channel under the same
`import thirst::text` policy. Use the same Python Unicode database version
when reproducing results across installations, especially for recently
assigned characters. NFC and NFD preserve canonical equivalence. NFKC and
NFKD also apply compatibility mappings that can merge distinct spellings.
Both hosts enforce the 1 MiB UTF-8 limits before and after the operation.
They refuse more than 30 consecutive nonstarters after the chosen
decomposition to bound canonical reordering work.


### Unicode result costs

All three namespaces below share one sequence allowance. The example
prints `2` with `--max-total-sequence-units 9`. With eight units both
hosts stop before printing.

~~~thirsty
import "thirst::text" as t
import "thirst::casing" as c
import "thirst::grapheme" as g
drink clean = t.trim(" ß ")
drink label = t.normalize(c.upper(clean, "und"))
pour size(g.split(label))
~~~

Trimming leaves one UTF-16 unit. Uppercasing produces `SS` and costs two.
Normalization costs two more even though the characters stay the same.
Splitting costs two list slots plus two text units. Use `g.count(label)`
to count clusters without allocating a list or spending the four split
units. A supplementary character takes two UTF-16 units even when it forms
one cluster. The [execution limits](EXECUTION_CONTROL.md#total-sequence-results-in-one-run)
apply across functions and imports.

### Locale-aware Unicode casing

Import `thirst::casing` to convert text with an explicit Unicode casing profile.

```thirsty
import "thirst::casing" as casing

pour casing.lower(@"I\u{130}", "tr")
pour casing.upper("Straße", "und")
```

Both `lower(value, locale)` and `upper(value, locale)` return a String.
`und` selects default casing. `tr`, `az`, and `lt` select Turkish,
Azerbaijani, and Lithuanian tailoring. Profile codes are ASCII
case-insensitive. Other codes produce a catchable data error.

Both hosts apply the pinned Unicode 17.0.0 rules, including contextual Greek
final sigma and the position of combining dots in language-specific casing.
Case conversion operates directly on the original Unicode scalars. Use `thirst::text.normalize` for explicit normalization.
Casing uses bounded input, output, and scan work.

The policy must allow importing `thirst::casing`. Its operations have no
ambient effects and may run within an explicit empty function effect bound.
The casing tables can be regenerated with
`python scripts/build_casing_tables.py UCD_DIRECTORY src/utf/thirsty_lang/_casing_data.py`.
The generator checks the hashes of the
[Unicode 17.0.0 data files](https://www.unicode.org/Public/17.0.0/ucd/).

### Unicode grapheme clusters

Use the `thirst::grapheme` namespace to work with Unicode extended grapheme
clusters, including combining-letter sequences, Hangul, regional flags,
Indic conjuncts, and emoji joined with a zero-width joiner.

~~~thirsty
import "thirst::grapheme" as grapheme
drink family = @"\u{1F469}\u{200D}\u{1F469}\u{200D}\u{1F467}\u{200D}\u{1F466}"
drink sample = @"e\u{301}" + family + @"\u{1F1FA}\u{1F1F8}"
drink total: Int = grapheme.count(sample)
drink parts: Reservoir[String] = grapheme.split(sample)
drink select: Callable[String, Int, Int, String] = grapheme.slice
drink middle: String = select(sample, 1, -1)
~~~

The example counts three clusters. Split returns the original spelling of
each cluster, in order. The slice selects the entire family emoji, including
its joiners. No operation normalizes the text.

`grapheme.slice(text, start, stop)` returns a String. Both positions are
required integers. Positions start at zero and exclude the stop position.
Negative positions count back from the end. Positions outside the text
clamp to its ends. Empty and reversed intervals return the empty string.
The split, count and slice functions also support typed callable bindings.

All three accept up to 1 MiB of well-formed UTF-8 input. Each scan costs
one step per started block of 256 Unicode scalars. Split returns at most
65,536 parts. Count and slice stream boundaries without collecting a list
and accept more clusters. Slice scans the full input once, or twice if
either position is negative. It reserves only the UTF-16 units of the
selected text before copying it.

The policy must allow the `thirst::grapheme` import. The namespace can be
used in functions with an empty effect bound after import. Node invokes
the same segmentation implementation through the import-authorized
private broker. Existing String length, indexing and slicing retain
their scalar semantics.

Thirsty-Lang uses the Unicode 17.0 default extended boundary rules on both
hosts. The vendored tables are regenerated from the three distribution
files accepted by `scripts/build_grapheme_tables.py`. That script checks
their SHA-256 hashes. The test suite checks all 766 cases from the official
17.0.0 GraphemeBreakTest. The Unicode data license is included in the
source and wheel.
[Unicode 17 rule specification](https://www.unicode.org/reports/tr29/tr29-47.html) ·
[Unicode 17 data](https://www.unicode.org/Public/17.0.0/ucd/) ·
[Unicode data license](https://www.unicode.org/license.txt)

### Calendar dates and UTC timestamps

On the reference and governed Node hosts, `thirst::time` provides
Gregorian calendar arithmetic for years 0001 through 9999.
`add_days(date, count)` shifts by days. `add_months(date, count)` shifts by
months and clamps the day to the last valid day of the result month.
`days_between(first, last)` returns the signed day difference, and
`weekday(date)` returns 1 for Monday through 7 for Sunday.
Dates use the exact `YYYY-MM-DD` spelling.

`parse_instant(text)` converts a timestamp into an `Int` count of Unix
microseconds. The format is `YYYY-MM-DDTHH:MM:SS` with up to six
fractional digits and an explicit `Z` or numeric offset such as `+01:30`.
Use `format_instant(micros)` for UTC text with six fractional digits and
`utc_date(micros)` for the UTC calendar date. The supported timeline uses
ordinary seconds 00 through 59 and fixed offsets, and the resulting UTC
instant must fall within the supported years.

Calendar calculations require the module import grant. They use their
arguments as inputs and can run in pure modules. `now()` reads the live
UTC clock as text, and `epoch_ms()` reads it as an integer count of Unix
milliseconds. These operations require separate TARL `read` permissions
for `thirst::time.now` and `thirst::time.epoch_ms`. Passing a clock
function through an alias or an imported module retains its pure-scope
restrictions. The reference host retains its existing `sleep` operation.


### Named IANA time zones

Use `thirst::timezone` for exact conversion with the bundled IANA 2026f
snapshot. Both the reference host and governed Node use the same 598 zone
names and aliases, including historical UTC offsets.

```thirsty
import "thirst::timezone" as zone

drink instant = zone.resolve_local("2024-11-03T01:30:00", "America/New_York", "later")
pour zone.format_local(instant, "America/New_York")
pour zone.offset_seconds(instant, "America/New_York")
```

`resolve_local(text, zone, occurrence)` accepts a local timestamp without an
offset, with up to six fractional digits. It returns an Int of Unix
microseconds. Use `"reject"`, `"earlier"`, or `"later"` to select the
occurrence of a repeated wall time. A skipped wall time produces a data
error for every selection. `format_local(instant, zone)` returns a local
timestamp with six fractional digits and a numeric UTC offset. Historical
offsets can include seconds. `offset_seconds(instant, zone)` returns
the signed offset as an Int.

The policy must allow importing `thirst::timezone`. These operations
use the bundled data offline and can run under an empty effect bound.
They use the language's Unix-microsecond timeline for years 0001 through
9999. The archive is generated with `scripts/build_timezone_data.py`
from the hash-pinned [Python tzdata 2026.6 wheel](https://pypi.org/project/tzdata/2026.6/).


### Exact decimal arithmetic

Import `thirst::decimal` to work with immutable `Decimal` values on the
reference and governed Node hosts. Decimal construction accepts base-10
text through `parse`, or an exact `Int` through `from_int`. Text accepts an
optional sign and exponent, with an ASCII digit before any fractional point.
Use `to_int` when the value is integral.

```thirsty
import "thirst::decimal" as decimal
drink amount: Decimal = decimal.parse("0.1") + decimal.parse("0.2")
drink share: Decimal = decimal.divide(amount, decimal.from_int(8), 3, "half_even")
pour decimal.format(share, 3, "half_even")
```

Built-in `+`, `-`, `*`, `%`, unary negation and comparisons operate on
decimals. Remainder uses the dividend's sign. Int and Float are separate
domains. Arithmetic with one of those types requires an explicit conversion.
Use `divide(a, b, scale, rounding)` for division, `quantize(value, scale,
rounding)` for rounding, and `format(value, scale, rounding)` for fixed-scale
text. Rounding modes are `half_even`, `half_up`, `down` (toward zero),
`up` (away from zero), `floor` and `ceiling`.

Each value has up to 128 coefficient digits and 38 fractional places
after trailing fractional zeros are removed. Parse accepts up to 256
characters and exponents from -128 through 128. Operations that exceed
the representable range fail. `Decimal` annotations check scalar bindings,
arguments and returns as well as typed collection members and struct fields.
Format decimals as text before writing JSON or passing a decimal value to a
TARL context. The import requires an `import thirst::decimal` policy grant.
Arithmetic has no ambient effects, so pure modules can perform it.

### Exact decimal summaries

`thirst::decimal` can summarize a reservoir or tuple of up to 4,096 Decimal
values. Convert integer values with `from_int` and base-10 text with `parse`
before adding them to the sample.

| Function | Result |
|---|---|
| `sum(values)` | Exact sum, including zero for an empty sample. |
| `mean(values, scale, rounding)` | Arithmetic mean rounded once at the requested scale. |
| `median(values, scale, rounding)` | Middle sorted value, or the mean of the two middle values for an even sample, rounded once at the requested scale. |

Mean and median require at least one value. They use the same scale and
rounding modes as `divide`. All three apply the Decimal coefficient and scale
limits to the result after internal exact arithmetic. The original sample
keeps its order. Both hosts charge each sample to the active execution budget.
For a sample of size n, median reserves `n * ceil(log2(n))` steps before
sorting and charges one more step before returning.

~~~thirsty
import "thirst::decimal" as decimal
drink readings: Reservoir[Decimal] = [
    decimal.parse("1.2"), decimal.parse("1.6"), decimal.parse("5")
]
pour decimal.format(decimal.mean(readings, 2, "half_even"), 2, "half_even")
pour decimal.format(decimal.median(readings, 2, "half_even"), 2, "half_even")
~~~

### Exact decimal variance and standard deviation

`thirst::statistics` computes the spread of Decimal readings on the reference
and governed Node hosts. Use a reservoir or immutable tuple of up to 4,096
Decimal observations. Repeated values each count as an observation.

| Function | Result |
|---|---|
| `variance(values, scale, rounding)` | Population variance, with divisor `n`. |
| `sample_variance(values, scale, rounding)` | Sample variance, with divisor `n - 1`. |
| `stddev(values, scale, rounding)` | Square root of the exact population variance. |
| `sample_stddev(values, scale, rounding)` | Square root of the exact sample variance. |

Population operations accept one or more observations. Sample operations
require at least two. All four return a Decimal rounded once to the requested
scale, with the same rounding modes and result limits as `thirst::decimal`.
Standard deviation takes its square root before rounding. Large common offsets
and small differences retain their precision because all accumulation uses
exact integers. Both hosts charge input validation, each accumulation, and
each square-root iteration against the active execution budget.

~~~thirsty
import "thirst::decimal" as decimal
import "thirst::statistics" as stats
drink readings: Reservoir[Decimal] = [decimal.parse("2"), decimal.parse("4"), decimal.parse("6")]
pour decimal.format(stats.stddev(readings, 4, "half_even"), 4, "half_even")
~~~

This prints `1.6330`. The run policy must admit imports of
`thirst::decimal` and `thirst::statistics` and the write to `stdout`.
The statistics operations themselves perform only bounded arithmetic.

### Guarded in-place text output

This reference-host program writes a report in an existing `outputs` directory.

```thirsty
import "thirst::fs" as fs
fs.write_file("outputs/report.txt", "verified report")
```

With `thirsty run save.thirsty --policy save.tarl --path-guard-root outputs`,
allow the `thirst::fs` import and `write` on the destination's canonical
absolute path. The guarded writer opens that name through held handles on
Linux and Windows. It checks the opened file before truncating it, refuses
links encountered during the open, and creates a new regular file when the
destination is missing. Windows needs OS list access on the containing
directory and its ancestors.

`write_file` uses the host's text encoding and newline translation, returns
the character count, and rewrites an existing regular file in place. A
cancellation observed before truncation preserves existing bytes. Opening
a missing destination creates a file, so a later cancellation can leave it
empty. A write already in progress can finish or leave partial output. Use
`write_file_atomic` when readers need to see a complete publication.

### Atomic file output

On the reference and Node hosts, `thirst::fs.write_file_atomic(path, text)`
creates a new file or replaces an existing regular file with complete UTF-8
text. The result is the number of Unicode code points written. The output
limit is 1 MiB of UTF-8. Use a forward-slash relative path under the host's
working directory, with existing, exactly spelled directories. Hosts refuse
links, reparse points, special files and names reserved for staging.

A governed CLI run requires `import thirst::fs` and a `write` rule for the
specific target. For example, `thirst::fs.write_file_atomic:results/report.txt`
grants the named output when used as the exact `target` in an allow rule.
Pure scopes refuse the operation, including through a callback or alias.

This program writes one report to an existing `results` directory.

```thirsty
import "thirst::fs" as fs
fs.write_file_atomic("results/report.txt", "verified report")
```

For `thirsty run save.thirsty --policy save.tarl --path-guard-root results`,
put the canonical absolute destination in the policy's `write` rule. The
reference host fixes the absolute destination before the first policy decision
and checks the same destination again before publication. A change to the
working directory during a policy callback cannot change the destination.
Reference runs without a root guard and governed Node use the
operation-prefixed policy target shown above.

The host stages and syncs the new bytes in the containing directory before
performing a single publication. A denied or cancelled operation before
publication leaves an existing destination intact. Concurrent creators cannot
overwrite the winner. Replacements of the same existing name publish one
complete file at a time.

Use a host-owned directory on a supported Linux or Windows local filesystem.
Windows also needs OS list access to the output directory and its ancestors
to keep those names pinned during publication.
Publication installs a new file with its own metadata. Linux staging uses
owner-only permissions, and Windows staging inherits the directory ACL.
Restrict access to the containing directory to the writer and intended
readers. Directory durability after power loss depends on the filesystem.
A process terminated before acknowledgement may have published already or
left a staging file. Inspect the output before retrying an interrupted run.

### Binary files

The reference and governed Node hosts provide two operations for raw octets.

- `thirst::fs.read_bytes(path, max_bytes=1048576)` returns immutable `Bytes` from a regular file. An optional integer limit from zero through 1 MiB controls the largest permitted input. A file above that limit fails without returning a prefix.
- `thirst::fs.write_bytes_atomic(path, data)` accepts immutable `Bytes` of up to 1 MiB and returns the number of bytes published. It uses the atomic publication and audit receipts described above.

Both operations preserve every byte, including NUL and invalid UTF-8. Use
forward-slash relative paths with the exact spelling and an existing parent
directory under the working directory. Links, reparse points, special files
and reserved names are rejected.

The TARL policy needs the `thirst::fs` import grant and a separate rule for
each effect. For the example below, use
`thirst::fs.write_bytes_atomic:report.tscgb` as the `write` target and
`thirst::fs.read_bytes:report.tscgb` as the `read` target. The example also
requires the `thirst::tscgb` import and a `write` grant for `stdout`. On the
reference host with `--path-guard-root`, authorize the canonical absolute
file target for each action.

```thirsty
import "thirst::fs" as fs
import "thirst::tscgb" as frames
drink report = frames.encode(@"water \u{3BB}")
fs.write_bytes_atomic("report.tscgb", report)
pour frames.decode(fs.read_bytes("report.tscgb"))
```

### Governed UTF-8 file lines

`thirst::file_lines.read(path[, chunk_bytes[, max_line_bytes]])` returns a
replayable `Unfold[String]` over a portable relative file path. Construction
validates the arguments. File reads begin on the first pull, and each
traversal starts at offset zero. Use a stable file for a consistent traversal.

The default chunk is 16 KiB. Set a chunk size from 1 through 65,536 bytes.
The default line limit is 1 MiB and accepts 1 through 1,048,576 bytes. The
limit counts encoded bytes before the LF delimiter, including any CR byte.
LF separates lines, CRLF loses the CR, and a final unterminated line is
returned as written. Blank lines are preserved. Malformed UTF-8 and overlong
lines raise recoverable errors.

```thirsty
module incoming: governed
import "thirst::file_lines" as files
drink lines: Unfold[String] = files.read("incoming.txt", 4096, 65536)
for line in lines {
    pour line
    break
}
```

TARL governs `import` on `thirst::file_lines`, `read` on
`thirst::file_lines.read:incoming.txt`, and `write` on `stdout`. Each
positioned read and each pull from a buffered chunk uses the same exact read
target under the creator's and the current consumer's restrictions. Bytes
read into the chunk count against the run's file-input allowance. Leaving
the loop early prevents further reads.

### Positioned binary file reads

`thirst::file_chunks.read(path, offset, max_bytes)` returns immutable
`Bytes` from a regular file on the reference interpreter and governed Node
on Windows and Linux. The offset is a zero-based `Int` from zero through
`9223372036854775807`. The limit is an `Int` from 1 through 1,048,576.
The host requests at most that many octets from the held file. A read can
return a shorter chunk. An offset at or beyond EOF returns empty `Bytes`. Each call
opens the then-current file, so separate reads observe it at their
respective read times. The hosts charge one execution step per group of up
to 256 returned bytes.

```thirsty
import "thirst::file_chunks" as chunks

drink mut position: Int = 0
drink mut part: Bytes = chunks.read("report.bin", position, 65536)
refill (length(part) > 0) {
    position = position + length(part)
    part = chunks.read("report.bin", position, 65536)
}
pour position
```

The program counts the bytes in a potentially large binary file. Its policy
requires `import` on `thirst::file_chunks`, `read` on
`thirst::file_chunks.read:report.bin`, and `write` on `stdout`. The read
permission applies to every chunk, including the EOF check. Programs may
call it inside a function that explicitly allows the file's read target.
The reference host with `--path-guard-root` requires the canonical absolute
file target. Both hosts use the held-file path rules described above.

Governed Node supports module-scope `struct` and `enum` declarations.
Constructors can be called directly, through a callable alias, or with
`new`. An enum variant belongs to its declaration even if another enum
uses the same variant name. Enum names reserved by the reference
representation are rejected. A struct checks every field before construction
and checks later writes, including through `Any` aliases. Writable
collections preserve the checked declaration identity of their elements.
An immutable, checked constructor alias can appear in a field or
collection type. Mutable constructor variables remain callable.
Struct fields support scalar types, nominal types, and the governed Node
list and dictionary contracts. Select individual fields
for portable output or JSON.

### Binary integer fields

`thirst::binary` converts one fixed-width field between native `Bytes` and exact
`Int` values on the reference and governed Node hosts.

| Call | Behavior |
| --- | --- |
| `encode_int(value, width, order, signed)` | Produce exactly `width` bytes from an `Int`. |
| `decode_int(data, order, signed)` | Interpret all the supplied `Bytes` as one `Int`. |

Width is 1 through 4096 bytes. Choose `"big"` for the most significant byte
first or `"little"` for the least significant byte first. Pass `true` for
signed two's complement or `false` for unsigned. An out-of-range value,
unknown byte order, invalid width, or wrong value type fails before producing
a result. The codecs preserve integers beyond the JavaScript safe-integer range.

```thirsty
import "thirst::binary" as binary

drink wire: Bytes = binary.encode_int(-258, 2, "big", true)
drink temperature: Int = binary.decode_int(wire, "big", true)
pour temperature
```

Both hosts spend a step per started block of 256 bytes in either direction.
After checking that the integer fits, `encode_int` reserves the entire field
from the [shared sequence allowance](EXECUTION_CONTROL.md#total-sequence-results-in-one-run).
An invalid field consumes no result units. Decoding returns an integer and
costs no additional result units. With `--max-total-sequence-units 2` the
example prints `-258`. At one unit it stops before creating the field.
Import authorization covers access to the namespace. File reads, file writes,
and stdout use their own policy authorizations.

### Guarded local source imports on the reference host

Save this entry file as `main.thirsty`.

```thirsty
import "modules/calculation.thirsty" as calculation
pour calculation.answer()
```

Save this module as `modules/calculation.thirsty`.

```thirsty
glass answer() -> Int { return 42 }
```

In `imports.tarl`, allow `import` with the canonical absolute path to
`modules/calculation.thirsty` as the exact `target`, and allow `write`
on `stdout`. Run from the project directory.

```sh
thirsty run main.thirsty --policy imports.tarl --path-guard-root modules
```

Relative imports are resolved from the importing source file. On Linux and
Windows, a guarded import opens the authorized canonical path through held
handles and reads a regular file. Each active guard must allow the same name.
Each active lock must list that name and agree on its digest before it opens.
With `--locked`, the reference loader hashes the captured bytes before
decoding and parsing. Custom lock contexts in an embedded host must provide
`source_integrity(path)` for a guarded import. The loader checks live
authorization after those callbacks return. Nested imports and exported
functions retain the caller’s governance. The launcher opens the
command-line entry file.

### Retained functions from reference source imports

A function imported under a verified `LockedImports` context keeps the
canonical project root, full lock fingerprint, runtime fingerprint and
defining file digest from its load. The interpreter checks these against
the active locks when the function is called and before mediated effects.
A method, nested closure, suspended generator or `cascade` retains the same
requirements. A conflicting lock or withdrawal of an original lock provider
raises `GovernanceViolation` before the next guarded operation. A guest
`spillage` handler cannot convert this denial into a successful return.

An embedding host can replace a lock with a newly verified equivalent lock
for the same root. After an upgrade, import the module again and use its new
exports. Even if the defining file is unchanged, a different dependency
inventory invalidates the retained function. The interpreter recomputes
the canonical fingerprint of the in-memory inventory, so editing a dependency
digest in place also blocks the call. Enabling a lock after an
unlocked import also requires a fresh import. Calls use the already loaded
code and the current lock contexts. They do not reread files on every call.

This applies to guest source imported through the reference interpreter
and the standalone file resolver. Custom Python lock adapters still govern
their own reads. Only the built-in verified lock supplies this source
identity. Directly supplied entry ASTs and arbitrary Python callbacks
remain trusted host inputs.

### Local source modules on governed Node

Use module-scope imports such as `import "workers/report.thirsty" as report`.
Paths are relative to the importing source file. Use forward slashes and the
exact file and directory names. Leading `./` and `../` are allowed if the path
stays inside the entry source's directory. Absolute paths, symbolic links,
reparse points and cyclic source dependencies are refused. Windows and
Linux support this profile. A shield module must be launched as an entry
point.

The compiler reads the local sources as build inputs. It checks each source,
records the SHA-256 of its bytes in `build.source_dependencies`, and embeds
the checked code in the JavaScript artifact. `run-js` reads the closure again
and verifies the whole artifact before starting Node. A dependency change,
including a comment or line-ending change, requires rebuilding. The closure
accepts up to 48 module initializations, 12 levels below the entry source,
256 KiB per dependency, and 4 MiB in total counting repeated imports.

Each import runs its module initializer only after the selected TARL policy
allows `action == "import"` with the dependency's absolute source path as
`target`. Use the native path spelling for the host running the artifact.
Imports in a shared dependency still undergo their own policy checks. Other
effects in the imported code retain their existing checks. A second import
creates fresh bindings and nominal identities, as on the reference host.
Pure and strict restrictions from the defining and calling modules apply
through exported functions, aliases and callbacks. Imported code shares the
entry program's Node execution limits.

### Type-check a local module graph

Governed Node builds use checker-resolved annotations when they emit runtime
contracts. Each imported module instance retains its own nominal type
identities. A callable's checked effect bound travels with its emitted
function, including an explicitly empty bound. The checker supplies the typed
`pour` value, `sip` destination and import binding to the Node emitter. Runtime
checks still apply the caller's authority and the active TARL policy. Calls
and constructors keep their original argument order, including named
arguments. Both pipeline operators keep their run-time fallback when the
stage value is not callable.

Governed Node also uses checked conditions, loop operands and case bindings
for branches, loops and enum matches. The compiler preserves branch scopes,
iteration limits and loop transfers. An effect in a selected branch still
requires its own runtime policy decision.

Checked control flow also supplies explicit return and yield values, thrown
values, handler bindings and finalizer bodies. The first `error` handler
catches ordinary failures. Later handlers receive diagnostics during checking,
but do not affect which bindings are definitely assigned after `spillage`.
Governance denials and execution stops propagate past guest recovery and cleanup.

On both hosts, `symbol Ready` declares a local immutable `String` whose
value is `"Ready"`. A module can export the binding for use as
`states.Ready`. The spelling alone grants no authority. For example,
`symbol ALLOW` creates an ordinary string and `pour ALLOW` still needs
permission to write to stdout.

For variable declarations and assignments, governed Node uses the checker’s
resolved binding types and write operands. An assignment evaluates the value
first, then the receiver and index when present. Typed mutable values retain
their runtime write checks when accessed through an `Any` alias.

`thirsty check FILE` reads the entry source and its module-scope local
dependencies as data. It uses the portable source path rules and limits
described above and reports diagnostics with the responsible file, line and
column. Use `--locked` from the project root to require the existing lock
and verify the exact captured source bytes.

Save these three files in one directory. First, `prices.thirsty`.

~~~thirsty
glass cost(units: Int, rate: Int = 5) -> Int effects [] {
    return units * rate
}
~~~

Save `report.thirsty`.

~~~thirsty
import "prices.thirsty" as prices

glass total(units: Int) -> Int effects [] {
    return prices.cost(rate: 4, units: units)
}
~~~

Save `main.thirsty`.

~~~thirsty
import "report.thirsty" as report
drink amount: Int = report.total(3)
pour amount
~~~

~~~text
thirsty check main.thirsty
~~~

The check reports three source modules. Replacing `3` with `"three"` produces
a type error in `main.thirsty`. A return-type mismatch in `report.thirsty`
is reported there. Declared parameter and return types, named arguments,
default arguments and re-exported members remain visible across imports.
Two separate imports have separate nominal types. Explicitly dynamic values
retain the existing `Any` behavior.

Both execution hosts expose each local source module as a read-only snapshot
of its exports. A module is truthy even with zero exports. Importing the same
file twice creates two distinct modules. Printing a module shows `<module>`.
Read exports with member access. Through `Any`, a string
index can also read a named export. Assignments through either form and
attempts to use the namespace as writable dictionary data fail at runtime.
Exported lists, dictionaries, and structs keep their own identity and mutation
contracts. To publish an updatable value, export a mutable object or a
function that owns the update.

Rebuild governed Node artifacts that include local source imports when
upgrading to the read-only namespace implementation.

The command checks source and exits. Initializers and guest effects run
during `thirsty run` or `thirsty run-js` with the chosen runtime policy.
The portable graph requires local imports at module scope.

### Imported types in governed Node builds

`thirsty build --policy` and `thirsty run-js` type-check local dependency
closures with the same rules as `thirsty check`. An invalid call or export
reference fails with its file and source position before a build writes an
artifact or a launch starts Node. The code generator uses the checked types
from the exact captured dependency bytes.

On governed Node, bind an imported constructor to an immutable local name to
use its nominal type in annotations. Save `rows.thirsty` beside the entry.

~~~thirsty
struct Row { count: Int }
glass make(n: Int) -> Row { return new Row(n) }
~~~

Save `main.thirsty`.

~~~thirsty
import "rows.thirsty" as rows
drink Item = rows.Row

glass read(row: Item) -> Int effects [] {
    return row.count
}

pour read(rows.make(7))
~~~

Authorize the exact absolute `rows.thirsty` import and `stdout` in the local
TARL policy, then build and run.

~~~text
thirsty build main.thirsty --policy local.tarl
thirsty run-js main.js --policy local.tarl --authority reviewer
~~~

The artifact prints `7`. Importing the same source a second time creates
another nominal identity. A `Row` made by that second import cannot satisfy
the first import's `Item` contract. The static checker rejects a known
mismatch, and the Node runtime checks a mismatch arriving through `Any`
at the annotated parameter.

### Signed governed Node artifacts

A release operator can sign the exact bytes produced by the policy-bound
compiler. Create a dedicated Ed25519 key and give verifiers its public half
through an independently trusted channel.

```text
tarl keygen artifact-signer --key-id local-release --out release.key.json --pub release.pub.json
thirsty build app.thirsty --policy policy.tarl --artifact-signing-key release.key.json
thirsty verify-js app.js --artifact-key-file release.pub.json
thirsty run-js app.js --policy policy.tarl --authority reader --artifact-key-file release.pub.json
```

The build writes `app.js.sig.json` alongside `app.js`. Keep the private key on
the signing host. The signature binds the exact JavaScript SHA-256 and the key
ID. `verify-js` needs only the artifact, its sidecar and the trusted public key.
`run-js` requires the original compilation inputs as well. It checks the
signature over the same captured bytes it will pass to Node and rejects a
missing or invalid signature when a public key is selected. Use the same
`--locked` or `--context-schema` selections used at build time.

Artifact signing authenticates the delivered program. TARL still authorizes
each effect, and a shield still requires its own signed authority claim.
Signed artifact inputs have a 64 MiB limit. Selecting a release key accepts
any matching signed build under that key, including earlier builds. Select
a trusted public key for each release when earlier signatures must be retired.

### Operator-approved Node release channels

The deployment operator can pin a signer and approve the exact build for a
named release channel. Keep its SQLite store and companion files in an
operator-controlled directory outside the guest launch directory. The store
contains a public key and approval history. Protect its write access
independently from the compiler and artifact signer.

~~~text
thirsty node-release init ../operator/releases.sqlite3 --channel stable --artifact-key-file release.pub.json
thirsty verify-js app.js --artifact-key-file release.pub.json
thirsty node-release approve ../operator/releases.sqlite3 app.js --channel stable --previous 0 --sha256 REVIEWED_DIGEST
thirsty run-js app.js --policy policy.tarl --authority reader --release-store ../operator/releases.sqlite3 --release-channel stable
~~~

Substitute the SHA-256 of the verified, reviewed build for REVIEWED_DIGEST.
Use node-release status with the same store and channel to read the active
generation and digest. Include the active generation as --previous in the
next approval. If a second operator advances it first, the stale approval
fails. A valid signature alone leaves the release channel unchanged.

Advance by signing and approving a new build. An older signed build remains
ineligible while the newer approval is active. To restore earlier bytes,
use approve with --restore and that build's recorded generation and
reviewed digest. Restoration creates a new generation with a reference to
the original approval. Use verify-js with --release-store and
--release-channel to authenticate a delivery against the current approval
without launching Node.

A launch checks the protected approval after authenticating the captured
artifact and before starting Node. Launches that already passed that check
retain their admission. Use the separate shield stop control to stop
shield effects. The launcher still verifies source and policy, and the
shield requires its own authority claim. This local profile trusts the
operator's database and directory. Replacing that store with an older
backup replaces its approval history.

#### Suspend and resume a release channel

An operator can stop new launches without access to the artifact or its
signing key, including before a channel has its first approval. A suspension
records a reason and advances the channel
generation. Get the new generation with node-release status.

~~~text
thirsty node-release suspend ../operator/releases.sqlite3 --channel stable --reason "Reviewing release integrity"
thirsty node-release resume ../operator/releases.sqlite3 app.js --channel stable --previous SUSPENSION_GENERATION --sha256 REVIEWED_DIGEST
~~~

Ordinary approval leaves the suspension in force. Resume requires the
exact suspension generation, a valid signature under the pinned key, and
the SHA-256 of the reviewed build. Choose the last active build or a
reviewed replacement. Use --restore GENERATION when returning to a
different historical build. An optional --previous on suspend limits it
to a particular generation. Leaving that option out lets the operator
suspend the channel even while another operator is approving a release.

The suspension changes future admission for ordinary and shield launches.
Use shield-stop for effects in an already admitted shield run. Existing
channel databases retain their history and upgrade transactionally on a
successful write. Use a version of the launcher that supports the upgraded
store schema.

### Locked builds and launches

From the project directory containing `thirsty.lock`, use `thirsty lock` to
record an approved source baseline. For Node, build and launch with the
host-selected TARL policy and the same V2 lock.

```text
thirsty lock
thirsty build src/main.thirsty --locked --policy policy.tarl
thirsty run-js src/main.js --locked --policy policy.tarl --authority operator
```

A locked Node build records the verified lock digest in the artifact and
`build.project_lock`. Launch compares the artifact to a fresh compilation
using the verified project lock. The compiler checks the exact entry and
dependency bytes it consumes. An omitted source, a changed source or
runtime, or a different verified lock blocks the launch before guest code
starts. JSON whitespace and member order do not affect the lock digest.
Regenerate the lock and rebuild after approving changes. Shield launches
also accept `--locked` and still require a signed grant.

The V2 lock binds project sources, the manifest, bundled runtime source
and Python version. Treat the lockfile and installed runtime as trusted
configuration. The lock does not pin the Node binary or sign the artifact.
TARL still decides whether each effect is authorized.

Other statements, namespaces and host calls require support before a build can
emit them. LLVM's `closed-scalar-i32/v1` profile evaluates bounded closed
expressions/local functions at build time, requires signed-i32 intermediates,
and emits the verified constant entry result. The Int `main` binding becomes
the process return value, subject to OS exit-code conventions; it does not
export callable language functions. It is not a general LLVM backend. All
targets reject uninitialized strict-mode declarations before artifact emission.
Governed Node supports list, string, tuple and bytes slices. It uses Unicode
code points for strings and retains the original kind of the sequence.
Scanning text and copying selected elements consume the step budget.
Legacy standalone JS and LLVM reject slice expressions before artifact
emission. The Pyodide reference host requires the matching source described
below.
The supported build example is `src/utf/examples/compiler_scalar.thirsty`.
Use `thirsty build app.thirsty --target js --policy policy.tarl`, then
`thirsty run-js app.js --policy policy.tarl --authority reader`. The installed host
compares the source and policy against the artifact before launching Node. Each
output uses the TARL broker under the host-provided subject. Governed Node supports
insertion-ordered dictionaries with immutable keys and recursive types such
as `Dict[Int, Reservoir[Int]]` and `Dict[String, Dict[Bytes, Int]]`. Binding a
collection installs its writable type constraints throughout the contained values,
including aliases reached through arguments or returns. Invalid values leave the
target and its attached constraints intact. List indices retain the reference rules
for negative offsets and bounds. Dictionaries reject duplicate literal keys,
mutable keys and reads of missing entries. Other container annotations and
unmodeled effects are rejected at build time. Rebuild existing governed Node
artifacts after upgrading the compiler so their runtime matches the installed
launcher. To preserve intentional output from a program that relied on
automatic `main` display, add `pour main` and keep the `write stdout` permission.
The governed manifest records `implicit_main_output: false`.

The compatibility JS, LLVM and Pyodide targets require the explicit loss flag
and store the disclosure before executable output.

Pyodide retains the reference interpreter but has no configured host policy or
authority. Its explicit build opt-out can permit compatibility execution for
headerless/Core input; a governed declaration still requires governance and
denies effects without policy. The manifest records the opt-out request and
the artifact's effective governance separately. A manifest may remain after a
later build failure; it does not certify successful artifact production.
Sequence repetition is capped at 1,000,000 elements or UTF-16 code units on both hosts.
Standalone compatibility JS retains its own formatting for generated `main` output.
Pyodide pins the package version and checks all bundled `utf` Python source
files before importing the language. This fingerprint excludes the Python ABI,
native libraries, and downloaded dependencies. A wheel with different source is
refused even if its version matches. The published 0.9.0 artifacts were verified
against the recorded release source. A Pyodide page generated from changed
post-release source cannot silently use the older published wheel; it needs
a matching runtime distribution. Browser dependency download/installation
remains an external boundary and was not verified by the local bootstrap and
generated-JavaScript tests.

Shadow structural signatures include the slice receiver and every bound, and
effect analysis visits those expressions. Symbolic and sampled convergence
analysis explicitly abstain on slice semantics. Unknown AST subclasses are
rejected by structural proof and compiler gates and remain unsupported by
symbolic/sampled analysis; inheritance from a known node is not proof that its
additional behavior is safe to ignore.

OS isolation, complete runtime resource limits, descriptor-relative file I/O,
full static effect typing, and a constrained Python bridge remain planned.
The reference interpreter checks the [defining lock of imported guest
functions](GENERAL_PURPOSE_LANGUAGE.md#retained-functions-from-reference-source-imports). Arbitrary
Python callbacks and host-supplied ASTs still depend on trusted embedding.
Static obligation reports are syntactic and
do not claim complete discovery through dynamic calls or imported-module bodies.
Robotics and swarm work is deferred until priority fixes and the general-purpose
language milestones are implemented and verified.
