# Execution control and lexical scope

Thirsty-Lang 0.9.25 gives each reference interpreter finite cooperative
execution limits, ownership of its active state, shared import scheduling and
explicit teardown. Native callables resolve lexical names in their defining
scope. Process isolation and the broader M4 portable-execution requirements
remain development milestones. [M4.1 verification record](operations/M4_EXECUTION_CONTROL_VERIFICATION.md)

## Governed Node execution limits

Ordinary governed artifacts launched with `thirsty run-js` have finite
defaults of 1,000,000 steps, 64 nested calls, 30 seconds, and 1 MiB of guest
stdout. Set `--max-steps`, `--max-call-depth`, `--timeout-seconds`, or
`--max-stdout-bytes` on the host command
to override the corresponding limit. Steps count compiled statements,
evaluated expressions, loop entries, calls, and selected collection work.
Reference and Node counts use different execution units. Collection
callbacks and sort keys share the Node call-depth limit with their caller.

After verifying the artifact and policy, the launcher starts an elapsed-time
deadline for the Node process and its policy subprocesses. The policy
broker checks the deadline before running an admitted adapter and again
before sending output. On timeout or main-process exit the launcher closes
the entire execution scope. It signals the process group before reaping the
leader on POSIX and closes the containing Job Object on Windows. The Node
program receives its verified bytes only after the Job Object accepts it.
An effect admitted before expiry may already have produced output. Shield runs use their own supervisor
and limits. Rebuild governed artifacts with the compiler used to launch them.

### Private data calls on the governed Node host

The verified launcher opens one private data broker process on the first
request that needs a structured reply. The process handles one bounded
frame at a time. Each frame gets a fresh policy evaluation, effect-bound
check, and audit scope. File adapters continue to use the run's shared
input and output budget. The launcher keeps stdout on its direct
publication path.

A recoverable data error permits another request. A terminal verdict or
deadline closes the session. A failed transport stops execution, so a
request with an uncertain outcome is never retried automatically. At
ordinary exit, the launcher closes the request stream and waits for the
broker to finish. The outer process-group or Job Object deadline also
covers an in-flight broker request and its workers.

This transport changes the verified launcher. Existing artifact bytes,
signatures, and program source locations remain usable through the same
artifact verification rules.

### Ordinary Node stdout

The verified launcher starts a separate stdout broker on the first
eligible output request. The broker processes one request at a time and
exits with the launch. Every `pour` still checks permission before the
operand runs. It checks again just before publication. Nested output
performs its own checks in evaluation order. Each request gets fresh
policy, authority, effect-bound and audit checks.

The broker writes the approved UTF-8 bytes and newline directly to
inherited stdout. A separate pipe on descriptor 3 carries bounded
acknowledgments and diagnostics to the worker. The private data broker
continues to refuse stdout operations. Records larger than the frame
limit use the original direct process, subject to the same output budget.
A missing or malformed reply ends execution. The launcher never resends a
record whose publication is uncertain. The deadline still covers the
entire process tree. Shielded dispatch uses its separate grant and stop
controls.

## Windows process containment

On Windows 10 and Windows Server 2016 or later, `thirsty contain` can
apply a committed-memory ceiling, a hard wall deadline, or both around
`thirsty run` and `thirsty run-js`.

```powershell
thirsty contain --memory-bytes 536870912 --wall-seconds 30 -- run program.thirsty --policy launch.tarl --authority operator
thirsty contain --memory-bytes 536870912 --wall-seconds 30 -- run-js program.js --policy launch.tarl --authority operator
```

The supervisor creates the child CLI inside a Windows Job Object. The
memory ceiling measures committed virtual memory across the processes in
the job, including inherited descendants and nested jobs. Enter a byte
count of at least one system page. The supervisor rounds down to a page
boundary. When the job reaches its commit ceiling, Windows refuses
additional commitment that would exceed the allowance. The command
inherits standard input, output and error. The child Python CLI uses
unbuffered output and error streams to publish records as it runs. The
supervisor returns the child's exit status for a completed run.

The wall deadline starts before job creation and includes the child CLI's
startup, source and policy validation, and execution. The supervisor checks
the deadline again before accepting the child's exit status. On expiry, it
closes the job, waits for the direct child to terminate, and returns status 124. Operator interruption returns status 130. Closing the
job also terminates its remaining processes on ordinary exit. The command
inside the job performs its usual policy, authority, audit and artifact
checks. [Windows Job Object limits](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_limit_information)
[Windows nested jobs](https://learn.microsoft.com/en-us/windows/win32/procthread/nested-jobs)

## Linux process containment

On Linux, the same two `thirsty contain` commands work with systemd 254 or
later and a running user manager under `/run/user/<uid>`. The host needs a
unified cgroup v2 hierarchy, unprivileged user namespaces, and the cgroup
memory controller when using `--memory-bytes`. The service's user namespace
can restrict access granted through supplementary groups.

The launcher starts a transient service with read-only cgroup controls. It
checks those controls before executing the child CLI. The memory ceiling
applies to memory charged to the service's cgroup, including the bootstrap,
the language host, and descendants. With a memory limit, swap is disabled for
the service and a cgroup out-of-memory kill stops the entire group. Start-up
can fail when a budget cannot accommodate the bootstrap and language host.

Standard streams, working directory, arguments, and the caller's environment
carry through to the child CLI. A local socket authenticates the supervisor
and the service's main process before sending the arguments and environment.
The service definition contains the bootstrap identity. On normal exit,
interruption, or loss of the supervisor connection, systemd retires the
service and its remaining descendants, including children that started a new
session. The wall deadline includes service startup and language validation.
A completed program returns its exit status. Expiry returns 124 and operator
interruption returns 130. Both launch paths use the ordinary policy,
authority, audit, and artifact checks.

The resource boundary covers members of the service cgroup. Effects that an
authorized operation delegates to a separate service are subject to that
service's own limits. See the [systemd execution controls](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html)
and [systemd resource controls](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html).

## Cumulative stdout budget

Both hosts give ordinary runs 1,048,576 bytes of guest stdout by default.
`thirsty run` and `thirsty run-js` accept `--max-stdout-bytes N`. Set `N` to
zero to stop at the first guest write. The limit counts the canonical UTF-8
bytes of each formatted record, including its final LF and embedded line
breaks. A reference embedding sink can apply additional encoding or newline
translation. CLI diagnostics and host result display are outside this budget.

The budget is shared by the whole run, including imported calls and, on
the reference host, reentrant calls and cascades. A reference call into
another interpreter can tighten the limit for the remainder of the current
run. A fresh run gets a fresh allowance. A `pour` reached with no bytes
remaining stops before evaluating its expression.

### Formatting a record within the remaining allowance

Ordinary reference and governed Node runs account for the final line feed,
separators, field names and escaped text while formatting a record. Both
hosts visit list, dictionary, tuple, ordered set, result and struct values
incrementally. A shared value costs space at each occurrence. A reference
back to a container on the current path prints a cycle marker. Traversal
uses an explicit stack, so deeply nested values do not require a matching
number of host language calls. Large quoted strings and bytes use bounded
escape buffers. The reference host rechecks the live run as it builds the
record. The final reservation counts the whole record once.

For example, a 24-byte allowance stops `pour ["x" * 1024] * 4096` on the
first element. The output budget does not bound allocation while evaluating
the expression itself. Other limits still apply, including existing step
costs for tuple fields and quoting on Node. Host-provided Python objects
can run their own formatting code and remain trusted.

Each record must fit in the remaining budget before its stdout adapter may
write it. Exceeding the budget stops execution with status 1, including
through guest exception handlers. A previous publication can remain visible.
TARL still authorizes stdout separately. Audit may retain a preflight or a
reference publication intent for the stopped attempt. The stopped record has
no flushed receipt. An adapter failure after admission may leave the effect
uncertain.

Save this as `stdout-budget.thirsty`.

~~~thirsty
pour "é"
pour @"\u{1F4A7}"
pour ""
~~~

Save this as `stdout-budget.tarl`.

~~~tarl
when action == "write" and target == "stdout" => ALLOW
when true => DENY
~~~

~~~text
thirsty run stdout-budget.thirsty --policy stdout-budget.tarl --authority operator --max-stdout-bytes 8
thirsty build stdout-budget.thirsty --policy stdout-budget.tarl
thirsty run-js stdout-budget.js --policy stdout-budget.tarl --authority operator --max-stdout-bytes 8
~~~

The first two records consume three and five bytes. Both hosts stop at the
third record. With a limit of nine, the empty third record also fits.
Rebuild existing Node artifacts to adopt this runtime change. Shield runs
continue to use their signed one-use output grants and reject this flag.

## Cumulative file output budget

Both hosts give ordinary runs 16,777,216 bytes (16 MiB) of guest file output.
Use `--max-file-output-bytes N` with `thirsty run` or `thirsty run-js` to
set a nonnegative signed 64-bit limit. The reference embedding API exposes
the same setting as `ExecutionLimits(max_file_output_bytes=N)`.

Atomic text writes count canonical UTF-8 bytes. Atomic binary writes count
the length of the Bytes value. The reference host's legacy `fs.write_file`
counts canonical UTF-8 bytes while retaining its existing host text
encoding and newline handling. Empty payloads consume zero bytes.
Directory creation, removal, file reads, and stdout have their existing
authority and execution controls.

An admitted write reserves its payload bytes before opening or staging the
destination. The charge remains if a later I/O or publication check fails.
Each write still requires TARL admission. When a payload exceeds the
remaining allowance, the whole run stops with exit status 1 even inside a
guest exception handler. The stopped write does not create, stage, or
truncate its destination and does not record a publication intent. Earlier
effects may already be visible.

The allowance is shared across imports and calls, including reference
cascades and joined interpreters. A tighter reference embedding limit takes
account of bytes already charged. Each new run starts with a fresh
allowance. The verified launcher also enforces the budget on existing Node
artifacts. Rebuild an older artifact to get the specific stop diagnostic in
programs that read data. Shield launches use a separate supervisor and reject
this flag.

## Cumulative file input budget

Ordinary runs on the reference and governed Node hosts share a 16 MiB allowance
across `fs.read_file`, `fs.read_bytes`, and `file_chunks.read`. Set it with
`--max-file-input-bytes N` on `thirsty run`, `thirsty repl` or `thirsty run-js`.
Reference embeddings can set `ExecutionLimits(max_file_input_bytes=N)`. The
value must be a nonnegative signed 64-bit integer.

TARL still authorizes each read. The host charges raw bytes, including bytes
read for a request that later fails its per-call limit or UTF-8 decoding.
With no allowance left, the next admitted payload read stops before opening
the file. A read that needs more than the remaining allowance consumes at
most one extra byte to detect overflow and delivers no partial payload. A
budget stop ends the run even inside guest recovery. Each new run starts
with a fresh allowance.

Source imports, directory metadata, stdin, and file writes retain their own
controls. Reference calls, cascades, and joined interpreters share the same
file input allowance. The verified Node launcher supplies a single allowance
to its broker processes, including for existing artifacts. Rebuild an older
artifact to display the specific file input stop reason. Shield launches
use their own read grants and reject this option.

## Cumulative stdin budget

An ordinary run starts with 1,048,576 bytes of input allowance. Use
`--max-stdin-bytes N` with `thirsty run` or `thirsty run-js` to choose a
nonnegative limit. Each `sip` still needs its own TARL admission. The allowance
is shared across imported calls and, on the reference host, across joined
interpreters and cascades for the lifetime of the run. A fresh run starts
with a fresh allowance.

For redirected byte streams, the limit counts every consumed byte, including
LF, both bytes of CRLF, and bytes from malformed UTF-8 or oversized lines.
A line that ends within the allowance can be returned. When a read needs
another byte with the allowance spent, the run stops with exit status 1.
A partial line remains unavailable to the guest, and its unread suffix stays
in the stream. This rule also applies when checking for EOF after an
unterminated line that consumed the last available byte. EOF itself consumes
zero bytes. A zero-byte allowance permits no input read after admission.

Reference interactive and embedded text adapters supply a complete line.
They are checked before invocation when the allowance is zero, and the
returned UTF-8 text plus one canonical LF is charged before the guest sees
the result. Host-side buffering and cancellation remain properties of the
adapter. The Node launcher meters verified artifacts at the read boundary
without changing their signed JavaScript bytes. Shield modules reject the
ordinary input budget option.

## Cumulative network budgets

An ordinary run starts with 256 network operations and 16 MiB of network
payload delivery. Set the allowances with `--max-network-operations N` and
`--max-network-input-bytes N` on `thirsty run`, `thirsty repl`, and
`thirsty run-js`. Reference embeddings can set the corresponding
`ExecutionLimits` fields. Both values accept nonnegative signed 64-bit
integers. Every new run starts with fresh allowances.

TARL authorizes the effect first. An authorized dispatch attempt spends
one operation, including an attempt that fails to connect or start its
worker. A replayed HTTPS stream spends one operation each time it opens.
Task readiness checks, waits, joins, and cancellation use the original
operation. Stream pulls use the connection opened for that traversal.
The reference host also counts legacy HTTP and socket operations.
Closing a socket or stream is cleanup.

The byte counter measures HTTPS body bytes, the canonical address strings
returned by DNS, and payloads returned by the reference HTTP and socket
adapters. Each chunk or result must fit before guest delivery, and a
zero-byte allowance can admit an empty result. The underlying adapters
enforce their own limits on protocol framing, timeouts, and in-flight
responses. A canceled task retains its dispatch charge. Results admitted
for guest delivery spend the byte allowance.

An attempt that exceeds either allowance stops the run with exit status
1, including inside guest recovery. On the reference host, calls,
imports, and cascades share the balances. A tighter interpreter joining
the same run retains the existing charges. The verified Node launcher
passes both limits to its launch-owned private broker, which also serves
previously verified artifacts. Shield launches use their own effect
grants.

## Integer arithmetic limits

Set the ordinary host's integer arithmetic ceiling with
`--max-integer-bits N` on `thirsty run`, `thirsty run-js`, or
`thirsty repl`. Reference embeddings can set `ExecutionLimits.max_integer_bits`.
The default is 65,536 bits. Valid ceilings are integers from zero through
1,000,000, inclusive. A joining reference interpreter can lower the ceiling
for the current run.

The ceiling measures the bits in the absolute value of each `Int` operand
to numeric `+`, `-`, `*`, `/`, `%`, unary minus and `abs`, including `Int` operands
in mixed `Int`/`Float` arithmetic. Zero occupies zero bits for this check.
The resulting `Int` must also fit. Multiplication checks a lower bound from
the input widths before allocating the product, then checks the exact result
when the bound is one bit below its possible width. A violation stops the run
with exit status 1, including inside guest recovery.

For example, `abs(255)` fits eight bits and `abs(256)` stops the run under
the same limit. The check also applies when a program calls an alias of
`abs`. The selectors `min` and `max` compare existing values without integer
arithmetic. Each candidate after the first consumes one comparison step
in addition to argument evaluation and any work charged by the comparison.

[Collection sums](GENERAL_PURPOSE_LANGUAGE.md#collection-sums) spend one
step per visited item. Each addition checks both integer operands and the
integer running total, including intermediate values that would later
cancel. After a floating-point input, each subsequent integer operand
still has to fit. The scalar result costs no sequence units.

This ceiling covers native integer arithmetic. Source acquisition, sequence
sizes, and governed value projection have their own limits. Rebuild ordinary
governed JavaScript artifacts with the compiler used by the launcher and
re-sign them when signatures are required.

## Sequence result limits

Native repetition, concatenation and slicing share a ceiling of 1,000,000
result units per operation on the reference and Node hosts. One unit means
one UTF-16 code unit for String, one slot for a reservoir or tuple, and
one byte for Bytes. A supplementary Unicode character uses two UTF-16 units
even though `length` reports one code point.

The `+` operator checks the combined size before allocating a result.
`combine` applies the same check when joining two reservoirs. A failed check
raises a recoverable error and leaves the inputs intact. An accepted result
retains the existing shallow element identity. Numeric addition uses its
existing arithmetic rules.

Slices clip both bounds and validate the stride before measuring the result.
Only the selected positions count. A stride of zero raises a recoverable
error. String bounds use Unicode code points in either direction. For
example, `"a💧b"[::2]` costs two units and `"a💧b"[::-1]` costs four.
Node scans string input under the step budget without building a separate
array of all input characters. A full slice of a stored sequence consumes its
result size even if an immutable value can be reused.

A [range view](GENERAL_PURPOSE_LANGUAGE.md#range-indexing-and-lazy-slices)
only computes three integer bounds. It allocates no element slots and
uses no sequence result units. Iterating a view still spends steps, and
comprehensions over a view still charge their selected rows.

Scalar string comparisons charge one step per started block of 256 code point pairs,
including the first unequal pair. The scan ends at that pair or when either
operand ends. Empty strings require no pair comparisons. A common prefix of
256 characters followed by a differing pair costs two scan steps. Comparing
a 256-character string with a longer string that starts with it costs one.
String selection by `min` and `max` adds this charge to each candidate's
comparison step. No sequence result units are spent on the comparison.
Container equality, hashing and policy expressions have separate rules.

Direct list, tuple and byte comparisons charge for paired slots as they
are examined. Each visited pair costs one step. Nested sequences charge
their own visited pairs, and strings add their scalar scan cost. The same
charges apply when selecting sequences with `min` and `max`. Equality can
reject unequal lengths without visiting a slot. Ordering stops at the
first unequal pair. Comparing identical sequence objects requires no scan.
The nesting limit of 64 counts the outer pair. Hitting it raises a
recoverable error. Exhausting the step budget remains terminal. These
rules cover direct sequences and their nested sequence members. Dictionary
and set internals retain their own equality and key budgets.

For string `length` and `size`, both hosts charge one step per started
block of 256 Unicode code points. String `get` and bracket indexing
charge up to and including the requested character, starting at the
end for negative indices. An out-of-bounds integer costs one full scan.
An empty string has no scan cost. The Node host walks the original
text without allocating an array of characters.

[Membership](GENERAL_PURPOSE_LANGUAGE.md#membership-with-contains) in a
range checks the bounds and the step without walking the interval.
Searching a list, tuple or producer spends one step per examined element
in addition to producer work. Each candidate comparison adds the applicable
text scan or sequence pair charges. For example, finding a 257-character
string at the start of a list costs one element visit and two scan steps.
An identical sequence object needs only the visit. Unvisited candidates
consume no steps. The first match ends traversal and closes
a suspended generator. A terminal stop abandons it without guest cleanup.
String and Bytes searches charge the input and pattern separately, one
step per started block of 256 Unicode code points or bytes. A single
integer byte has no pattern charge.

Builtin `push` and the `thirst::reservoir` append operations also enforce the
one-million-element ceiling on an existing reservoir. The capacity check and
the typed write happen within the same mutation scope. A successful `pop`
releases one slot for future growth.

### Total sequence results in one run

Use `--max-total-sequence-units N` with `thirsty run` or `thirsty run-js`.
Embedded hosts can set `ExecutionLimits(max_total_sequence_units=N)`.
The default allowance is 16,777,216 units. The ordinary reference and Node
hosts accept integers from zero through `2**63 - 1`. Shield modules use
their own versioned execution controls.

Repetition in either operand order, concatenation, reservoir combination,
slicing, collection `sort`, builtin `split` and the text module's `split`,
`join` and `replace` consume the same allowance. The host checks the individual result first.
If accepted, the entire result counts before copying, including repeated
values and immutable results that the host can reuse. Empty results cost
zero. Discarding a result does not restore its allowance.

[Binary integer fields](GENERAL_PURPOSE_LANGUAGE.md#binary-integer-fields)
spend a step per started block of 256 bytes after the argument types, order
and width pass validation. Encoding checks the integer range next and
reserves one result unit per output byte before allocating the field.
A range error leaves the result allowance intact and retains any spent
steps. Decoding spends steps without charging for the scalar result.

[TSCG-B text frames](GENERAL_PURPOSE_LANGUAGE.md#portable-tscg-b-text-frames)
charge one unit per encoded byte, including the 44 bytes of overhead.
Encoding first checks scalar validity and the 65,535-byte payload limit.
It then spends a step per started block of 256 input code points and
reserves the full frame before the checksum scan. Decoding spends a step
per started block of 256 input octets inspected. Both operations spend
another step per started block of 256 header and payload bytes for CRC32.
On decode, only an exact, structurally valid frame reaches that scan.
The host charges the decoded UTF-16 units only after both integrity checks,
strict UTF-8 decoding and the zero-flags check. A malformed frame leaves
the result allowance intact. Steps already spent remain spent.

[JSON decoding](GENERAL_PURPOSE_LANGUAGE.md#json-result-costs) charges
array elements, object key and value slots and decoded UTF-16 text.
Each input must contain valid Unicode scalars and fit in 1 MiB of UTF-8
before its scan spends a step per started block of 256 code points.
Checked decoding scans the document first. A rejected schema cannot
restore the steps already spent on that document. The bounded decoder validates the complete document
before reserving the result. It then spends a step per returned value
node, including the root. The schema has its own validation work limit.
Malformed input and schema failures leave prior result charges intact.

JSON serialization spends one step per value visited and one per started
block of 256 code points in each input string or key. Repeated references
are counted separately and cycles are rejected. During traversal, both
hosts bound the combined UTF-16 units of strings and keys plus the ASCII
lengths of integers to 1,048,576. This lower bound limits input work.
After traversal, the encoder checks the full escaped size and reserves
the exact result before rendering. A step stop during traversal takes
precedence over a later escaped-size error. The Node
broker checks the remaining result allowance before sending a reply.
The Node host charges the actual result against its own running total.

[CSV parsing](GENERAL_PURPOSE_LANGUAGE.md#csv-result-costs) reserves row
and field slots plus decoded UTF-16 units before building the table.
Serialization reserves the UTF-16 length of the escaped document before
joining it. Malformed data and CSV format limits remain catchable and
spend no result units. Both hosts charge one step per started block of
256 input code points in the document or separately in each field for
serialization. Each row and field costs one additional step as it is
built on parse or visited on serialization. The Node broker checks the
remaining result allowance before encoding a reply.

[Unicode transformations](GENERAL_PURPOSE_LANGUAGE.md#unicode-result-costs)
spend the UTF-16 length of their output. This includes `text.trim`,
`text.normalize`, `casing.upper` and `casing.lower`. A grapheme split
spends the original text length in UTF-16 units plus one slot per cluster.
A grapheme count returns an integer and spends no sequence units.
A grapheme slice reserves the selected UTF-16 units before copying any text.
It scans the entire input even for empty intervals. A negative start or
stop requires one extra full scan to count clusters. The broker checks the
remaining allowance before returning the two UTF-16 offsets to Node. Invalid
forms, profiles and individual size violations remain ordinary errors
without a result charge.

Each operation spends a step per started block of 256 input code points.
Casing validates the locale before scanning the input. Lowercase mapping
includes a second input pass for context. Normalization and casing reserve
the validated result before charging a step per started block of 256
output code points. If both allowances run out at that point, the
sequence limit takes precedence.
Normalization uses the host Unicode library to compute the complete
normalized value before measuring it. The broker checks the remaining
allowance before serializing a result. Node independently charges the
validated reply against the running total. A short allowance stops the
run without publishing the result, even inside a `spillage` block.

[Collection conversions](GENERAL_PURPOSE_LANGUAGE.md#converting-text-and-binary-data)
share the allowance. After checking the input kind and individual size,
`tuple`, `to_list` and `bytes` reserve one unit per element before visiting
the input. Each visit spends one step. If `bytes` encounters an invalid
element, the reservation stays spent. Use a fresh top-level run to reset
the allowance.

UTF-8 encoding spends one step per input code point, reserves the exact
byte count and spends one step per output byte. Decoding spends one step
per input byte. It validates the encoding in bounded chunks and reserves
the resulting UTF-16 units before creating the full string. Malformed
input to either codec spends no result units. The individual ceiling is
1,000,000 bytes for encoded output or decoder input. A supplementary
character uses four bytes in UTF-8 and two result units when decoded.

[Ordered sets](GENERAL_PURPOSE_LANGUAGE.md#ordered-set-costs) reserve one
unit immediately before retaining a new member. The constructor, set
comprehensions and set algebra use the same rule. Each candidate still
costs a visit and any applicable key traversal steps. Invalid keys and
duplicates leave the result allowance unchanged. An error after a
successful insertion leaves its cost spent. `unique` charges each
distinct member once.

In a set comprehension each selected row spends a comprehension entry
before projection. After projection the host validates the key, checks
membership and the individual size ceiling, then reserves a result slot
for a distinct member. A short result allowance stops the run before
insertion. Earlier projection effects remain visible and later
projections never run.

[Dictionary snapshots](GENERAL_PURPOSE_LANGUAGE.md#dictionary-snapshots)
reserve one slot per key or value for `keys` and `values`. For `items`
each entry needs three slots, one in the result list and two in the
key/value tuple. Reservation precedes traversal. A snapshot spends one
step per entry. The `dict` constructor spends one step for every pair it
visits, even a malformed pair, in addition to key traversal costs.

[Combining collections](GENERAL_PURPOSE_LANGUAGE.md#combining-collections)
also spends this allowance. After checking all inputs and the cell limit,
`zip` reserves the row count times the number of inputs plus one slot per
row. That covers both the list and each row tuple. `flatten` charges each
leaf just before appending it. `unique` charges each distinct member
before retaining its first occurrence. Neither empty branches nor
duplicate members spend result slots. Traversal still consumes steps.
Recoverable errors such as cycles leave earlier charges spent.

[Collection transforms](GENERAL_PURPOSE_LANGUAGE.md#collection-transforms)
use the same allowance. Both `map` and `group_by` reserve one slot per
input item before copying. Each grouped value occupies one list slot.
The dictionary retains its separate key limit. A filter spends one slot
per retained item after evaluating the predicate and before appending.
A reduction spends no result units of its own. Operations inside callbacks
share the remaining allowance. Errors do not refund reservations.
The four functions spend one step per snapshot item and one per callback
dispatch in addition to ordinary call costs.

[Stable sorting](GENERAL_PURPOSE_LANGUAGE.md#stable-sorting) reserves one
slot per input item before copying or calling the key function. A later
key or comparison error leaves the reservation spent. Each copied item
and each key evaluation costs one step in addition to normal call costs.
Each merge pass costs one step per item moved, including a trailing run,
plus one step per comparison and the usual text and nested sequence costs.
Adjacent runs start at width one and double in width after each pass.

Splitting costs one slot per returned field plus the UTF-16 code units in
the retained text. For example, `split("a,,b", ",")` costs five units,
including one for the empty field. Splitting an empty string on whitespace
returns no fields and costs zero. Splitting it on a comma returns one
empty field and costs one. Joining and replacing charge the UTF-16 length
of the final string, including any separators or replacements used.
Each operation spends a step per started block of 256 input code points
per text argument. It also spends one step per literal match, whitespace
field or joined element.

For example, `"ab" * 3` costs six units. Joining that result to `"!"` costs
another seven. With a limit of twelve, the run stops before the join.
Exhaustion halts the run outside guest error recovery and cleanup. Earlier
effects remain visible. Calls and imported modules share the current total.
A joined execution domain can tighten the limit and cannot reset it. A
fresh top-level run starts with the full allowance.

This counter measures work by the named operations. Other allocations,
including literals and append operations, have separate rules. The count
does not measure resident memory.
Rebuild ordinary governed JavaScript artifacts with the compiler used by the
launcher. Deliver rebuilt signed artifacts through the configured signing and
approval workflow. The existing shield compiler output retains its versioned
format.

## Dictionary capacity

A native guest dictionary can hold up to 1,000,000 distinct keys. At
capacity, replacing an existing key still works. Adding a key through
subscript or member assignment or `thirst::json.set` raises a recoverable
error before the dictionary or any writable contract is changed. These
assignments preserve their existing value and target evaluation order.

The ceiling also applies to dictionary literals and comprehensions,
dictionary `combine`, and the collection library's dictionary construction
and grouping. Reference collection copies and merges obey the same ceiling.
Where a dictionary builder rejects duplicate keys, that rule still applies.
A failed builder leaves any destination assignment unperformed.

For portable dictionary keys, both hosts bound traversal to 100,000 values
per key and depth 64 with the root at depth zero. Each occurrence of a shared
tuple or ordered set counts. Traversing a child consumes a step. Inspecting
bytes consumes one step per started block of 256 bytes. A lookup or insertion
can traverse a key more than once. A traversal error is recoverable and a
host step-limit stop is terminal. These checks precede value evaluation in
literals and comprehensions. They do not bound custom hashing code supplied
by an embedding application.

Reference JSON and YAML decoders check each mapping as it is built.
The TOML adapter validates every decoded table, including tables nested
inside arrays, before returning the document. The TOML parse itself runs
before that validation.

Ordinary governed JavaScript artifacts require a rebuild with the compiler
used by the launcher. Re-sign rebuilt artifacts where signatures are used.
The shield artifact format is unchanged.

## Comprehension entry limits

The reference and governed Node hosts allow up to 1,000,000 entries in each
reservoir, ordered set or dictionary comprehension. Set `--max-comprehension-entries N` to
choose a lower ceiling for `thirsty run`, `thirsty run-js`, or `thirsty repl`.
The value must be an integer from zero through 1,000,000. An embedded
reference interpreter can set `ExecutionLimits(max_comprehension_entries=N)`.

Each comprehension starts with an empty result and inherits the host limit.
In the reference runtime, joined interpreter domains can tighten the limit
for subsequent entries. Clauses still evaluate their iterables and filters
in order, and a skipped row uses no capacity. A qualifying row beyond the
limit raises a recoverable error before evaluating its projection or either
dictionary projection. Within capacity, dictionary keys are validated and
checked for duplicates before their values are evaluated. Ordered sets charge
each selected row before projection, including duplicates. The hosts check
the resulting member immediately and retain only the first equal value.

A failed comprehension leaves its destination assignment unperformed.
Iterator cleanup follows the ordinary error path. Effects that already ran
in earlier rows, iterables, or filters can remain visible. A zero limit
allows empty comprehensions. Shield modules reject this ordinary limit option.

### Total selected rows in one run

`--max-total-comprehension-entries N` gives the run a shared allowance
for selected rows across reservoir, dictionary and ordered set comprehensions.
The default is 1,000,000. An embedded reference host uses
`ExecutionLimits(max_total_comprehension_entries=N)`. Both hosts accept
integers from zero through 2^63 minus one. The ordinary CLI accepts the
option for `run`, `run-js` and `repl`. Shield modules reject this option.

After the filter passes, the host checks the per-comprehension limit first.
If that check succeeds, the host reserves one entry from the shared allowance
before evaluating the projection. A dictionary pair costs one entry. Repeated
set members, duplicate dictionary keys and throwing projections consume their
reservations. A rejected filter consumes no entry. Nested comprehensions
reserve the outer row before starting the inner one.

For example, `[[n for n in [1, 2]] for row in [1, 2]]` needs six entries
in total. A limit of five stops before the second inner projection of the
second row. Exhausting the shared allowance terminates the run on the next
reservation, outside guest recovery and guest cleanup. Previously admitted
effects remain visible. This limit counts selected rows. It does not measure bytes or
other allocations.

An imported function shares its caller's remaining allowance. A joined
reference domain can only tighten the limit for the rest of the run. A
domain that joins with a limit below the work already spent stops the run
immediately. A new top-level run starts with a fresh allowance.

Rebuild and, where used, re-sign ordinary JavaScript artifacts containing
comprehensions with the compiler used by the launcher.

## Host API and default limits

The reference interpreter accepts one additional keyword-only option:

```text
Interpreter(
    opt_level=0,
    debug_mode=False,
    *,
    allow_ungoverned=False,
    execution_limits=None,
)
```

`execution_limits=None` selects `ExecutionLimits()` with these finite defaults:

| Field | Default | Accepted value |
| --- | --- | --- |
| `max_steps` | `1_000_000` | Exact Python `int`, greater than zero |
| `timeout_seconds` | `30.0` | Exact Python `int` or `float`, positive and finite, representable by the timer calculation |
| `max_call_depth` | `64` | Exact Python `int`, greater than zero |
| `max_stdout_bytes` | `1_048_576` | Exact Python `int` from zero through `2**63 - 1` |
| `max_stdin_bytes` | `1_048_576` | Exact Python `int` from zero through `2**63 - 1` |
| `max_comprehension_entries` | `1_000_000` | Exact Python `int` from zero through 1,000,000 |
| `max_total_comprehension_entries` | `1_000_000` | Exact Python `int` from zero through `2**63 - 1` |
| `max_total_sequence_units` | `16_777_216` | Exact Python `int` from zero through `2**63 - 1` |
| `max_network_operations` | `256` | Exact Python `int` from zero through `2**63 - 1` |
| `max_network_input_bytes` | `16_777_216` | Exact Python `int` from zero through `2**63 - 1` |
| `max_integer_bits` | `65_536` | Exact Python `int` from zero through 1,000,000 |

`ExecutionLimits` is an immutable dataclass. Booleans, numeric subclasses,
nonpositive values, infinite or NaN deadlines, and unrepresentable integer
deadlines are rejected with `ValueError`. Passing an object other than `None` or
an exact `ExecutionLimits` instance to `Interpreter` raises `TypeError`.
`interpreter.execution_limits` exposes the configured value.

The new public classes are exported by `utf.thirsty_lang`:

```python
from utf.thirsty_lang import (
    ExecutionBusyError,
    ExecutionClosedError,
    ExecutionError,
    ExecutionLimits,
    ExecutionStopped,
    Interpreter,
    Lexer,
    Parser,
)

source = "40 + 2"
lexer = Lexer(source)
parser = Parser(lexer.lex())
program = parser.parse()
if lexer.errors or parser.errors:
    raise ValueError("Invalid source")

limits = ExecutionLimits(
    max_steps=100_000,
    timeout_seconds=5.0,
    max_call_depth=32,
)
with Interpreter(execution_limits=limits) as interpreter:
    result = interpreter.interpret(program)
assert result == 42
```

Parsing in this example occurs before the execution budget starts. The context
manager owns the interpreter's lifetime; it does not combine separate calls in
its Python `with` block into one execution budget. Attaching a TARL runtime is
still necessary for operations whose governance gate requires a policy. The
arithmetic example performs no mediated external effect.

Source module headers, `force_mode`, and explicit host compatibility through
`allow_ungoverned=True` cannot turn off execution limits. Those settings retain
their existing governance and semantic-mode meanings.

## What the counters measure

A logical run begins when the host enters `interpret` or invokes an escaped
bound callable without an existing active run. Its state contains one start
time, a count of consumed steps, the current nested call depth, and an optional
latched stop reason.

A step is charged before each statement or expression dispatch, including nested
children reached through the interpreter's implementation dispatchers. Entering
an interpreter-bound callable also consumes a step. Consequently, empty loop
bodies still consume steps, and one large expression cannot avoid accounting by
placing its work below a single top-level expression node. These are interpreter
dispatch counts, not CPU instructions, byte counts, or a portable cost model.

`max_call_depth` limits active interpreter-bound callable entries, including
native functions, methods, constructors, and bound builtin wrappers. Arbitrary
Python operations inside a foreign callback are not counted as native calls.
Python can reach its own recursion ceiling before a host-selected large native
call limit; the execution layer converts an escaping `RecursionError` into a
latched stop with reason `host recursion limit exceeded`.

Elapsed time uses a monotonic clock. Checkpoints before and after executable
dispatches, foreign invocation boundaries, and governed handoffs observe the
deadline and cancellation. A stop is raised when the observed time is at or past
the deadline. This is cooperative observation: a running Python callback,
blocking OS operation, or large single arithmetic/allocation operation is not
preempted when the deadline passes.

The step counter permits exactly the configured number of charged steps. The
next attempted charge stops the run before that dispatch. Non-charging checks
still observe cancellation and deadline expiry. Step counts can exceed a newly
joined smaller limit when the caller already consumed more than that limit;
joining then stops before the new callee body executes.

## Caller, definer, and import composition

Calls, same-thread callbacks, nested `interpret`, cascades, and file imports
participate in the current logical run. They do not receive fresh counters or a
fresh start time. A callable also joins the execution domains retained by its
defining restriction frames. This retains caller and definer ownership alongside
the existing composition of governance restrictions.

For every newly joined domain, the effective step limit and call-depth limit
become the smallest limits joined so far. Its deadline is the shared run start
plus that domain's configured timeout; the earliest joined deadline wins. Work
already performed by the caller counts toward the new limit. For example, a
callee with a five-second timeout entered six seconds into a longer caller run
stops before its body.

These limits remain in force until the outermost run returns, even if the tighter
callee has already returned. All joined domains remain owned for that same
duration. Returning from a callee cannot restore a larger caller budget or free
the callee's state for a concurrent host call while the enclosing run continues.

An independent host call after completion starts a new run with new counters and
the domains it actually joins. This permits ordinary long-lived interpreter
sessions. It is not an aggregate quota across a session, host process, collection
of independent interpreters, or a series of separate host calls.

Imported `.thirsty` interpreters share the importing graph's execution domain,
four-worker executor, limits, and lifetime. Their environments remain separate;
their existing shared policy and authority bindings remain shared. Imported
top-level execution and exported callables cannot use an independent executor or
budget to avoid the importing graph's active run.

## Ownership, reentry, and cascade

One logical run owns each joined interpreter domain. A second execution that
tries to enter owned state receives `ExecutionBusyError` before its language body
or requested interpreter-mode change executes. The ownership check protects the
mutable interpreter environment and execution state across public execution and
bound-callable entrypoints.

Same-thread reentry is permitted as part of the current run. A callback can call
another retained native function or reenter `interpret` without deadlocking an
interpreter lock. Nested `interpret` on an already active interpreter restores
the caller's semantic mode and governance-floor state on return or failure. A
top-level call retains the existing behavior of selecting its program's mode.

`cascade call(...)` returns the completed result on both hosts. At the outer
cascade, the reference host explicitly hands the run's thread ownership to
its executor worker and waits for that worker. A cascade encountered by the active worker executes
its nested work on that worker before returning. It does not occupy every pool
worker with tasks that wait for another task in the same pool. Nested calls still
consume the shared call-depth and step budgets. Governed Node completes the
call on its current execution stack with the ordinary call and governance
checks and the same run's limits.

The reference host's explicit handoff preserves context and restores ownership when the worker
finishes or submission fails. Cancellation does not release the state while a
worker is still running. If the waiting caller is interrupted, the execution
layer signals a stop and awaits that same worker before releasing ownership. A
blocking foreign callback can therefore delay cancellation and teardown.

Copying a Python `ContextVar` context is not a thread-ownership grant. A copied
active run used on another thread raises `ExecutionBusyError`. Reusing a copied
context after its run has finished raises `ExecutionClosedError`; it cannot
revive the completed run. Copying context on the owning thread during the live
run remains reentry, with the same limits.

## Stops, cancellation, and teardown

`ExecutionError` is the common runtime-error base. The specific outcomes are:

| Exception | Meaning |
| --- | --- |
| `ExecutionBusyError` | Another execution owns the requested domain, or the host tried to close an active domain |
| `ExecutionClosedError` | The interpreter/import graph is closed, or a copied execution context has finished |
| `ExecutionStopped` | A limit, cancellation, or converted host recursion failure stopped the current run |

`ExecutionStopped.reason` identifies the stop and `.steps` reports consumed
dispatch/call-entry steps. Current reasons include `step limit exceeded`,
`deadline exceeded`, `call depth limit exceeded`, `host recursion limit exceeded`,
and `cancelled`. An interrupted cascade waiter signals `caller interrupted` for
the worker. Unwinding execution checkpoints can surface that latched
`ExecutionStopped` to the caller instead of the original interruption.

The first stop reason remains latched for the logical run. Swallowing its Python
exception inside a host callback cannot resume language execution or make the
outer run return successfully. The same applies when a callback cancels or
crosses its deadline and then raises an ordinary exception: the pending stop
remains observable. Contract and policy callback stops are not converted into a
successful authorization or a catchable guest failure.

Guest `spillage` handlers cannot catch execution-control exceptions. A `cleanup`
finalizer does not receive replacement fuel or permission to resume guest code
after a latched stop. Ordinary cleanup behavior remains available before such a
stop. Resource owners must therefore use host-level teardown for resources that
must be released after execution exhaustion.

`interpreter.cancel()` signals the active logical run and returns `True` if the
domain is active. It returns `False` when idle. It does not kill a worker, wait for
completion, close the interpreter, undo effects, or promise that a blocking
foreign operation has returned. Repeated cancellation of a still-active run is
allowed and does not replace an earlier stop reason.

`interpreter.close()` is idempotent while idle. It marks the whole import graph
closed and shuts down its shared executor. Subsequent `interpret` and escaped
callable entry are rejected. Closing active execution raises
`ExecutionBusyError` without silently abandoning that execution. A host that
needs to stop live work must signal cancellation, wait for its existing call or
worker handle to finish, and then close the interpreter. Context-manager exit
uses this same close behavior.

Joined domains remain active until the outer logical run finishes. Consequently,
a context manager created inside a running guest callback cannot close that
joined interpreter on its inner exit; arrange its lifetime outside the outer
run, or explicitly close it after that run has finished.

An attached `TarlRuntime` is borrowed. `Interpreter.close()` does not shut it
down, close its archive, or take ownership of the host's policy resources. The
host that created those resources retains responsibility for their lifetimes.
The CLI registers its own interpreter, runtime, and archive resources for
teardown as each is acquired, including setup failures and execution errors.
TARL's existing `shutdown()` uses `wait=False`; invoking it is not evidence that
all policy workers or external providers have terminated.

No stop, denial, exception, or close operation rolls back state mutations,
callback effects, output, filesystem operations, or audit records that already
occurred. A new independent run is allowed after a stopped run returns, but it
sees any retained state unless the host explicitly replaces it.

## Lexical scope is preserved across callable forms

Ordinary functions and lambdas already captured their defining environments.
M4.1 extends the same lookup contract to governed functions, morphs, and fountain
methods. Governed function bodies and contract expressions now enter a child of
their captured declaration environment. Fountain instances retain their class
declaration environment; field defaults, initializers, and later method calls
use that environment with the actual receiver bound for the invocation.

This prevents a caller-local name from replacing a free variable in a function,
method, or contract. For example, the following call denies its precondition:

```thirsty
drink permitted = false
glass target() requires permitted { return 7 }
glass caller(permitted) { return target() }
caller(true)
```

The caller's argument cannot replace the `permitted` visible where `target` was
declared. The same rule applies to free variables in `ensures` and `invariant`.
Escaped functions and bound methods retain enclosing local scopes after their
factory returns, and distinct factory calls retain distinct scopes. Receiver
binding, exact arity, evaluation order, and restoration of the caller environment
remain in force.

Lexical environments are retained by reference, not copied or frozen. This
repair does not make captured containers immutable, authenticate code or closure
provenance, or add every free variable to a policy proof. See
[governed value contexts](GOVERNED_VALUE_CONTEXT.md) for the separate projection
and proof boundary. Lookup scope and active governance restrictions remain
separate: retaining lexical names does not remove caller restrictions.

## CLI and REPL behavior

`thirsty run` and `thirsty repl` accept `--max-steps`, `--timeout-seconds`,
`--max-stdout-bytes`, `--max-stdin-bytes`, `--max-call-depth`,
`--max-comprehension-entries`, `--max-total-comprehension-entries`,
`--max-total-sequence-units`,
`--max-network-operations`, and
`--max-network-input-bytes`. Omitted values use the defaults
above. Invalid values fail
before interpreter/runtime/archive acquisition. `--unsafe-core` does not disable
these limits.

The `thirsty run` route for `.thirstofgods` currently rejects explicitly supplied
limit options instead of dropping them during delegation. The Gods reference
interpreter path uses its default limits and closes its owned interpreter.
The generated Pyodide interpreter launcher also uses explicit interpreter
lifetime management. These facts do not prove browser responsiveness,
cross-target resource equivalence, or complete Gods/compiled-target containment.

The REPL retains declarations for checking later submissions while executing
only the newly submitted statements. Earlier side effects are not replayed to
rebuild state. Each accepted submission is an independent execution run. A
runtime-failed submission can leave partial state or effects, so the REPL requires
`.clear` before executing more input. `.clear` resets language/checker session
state; it does not undo effects, replenish the limits of a still-active run, close
all external resource handles, or remove the configured execution limits. A
second module header also requires a cleared session.

## Concrete boundaries still requiring work

- Frontend and import limits bound source acquisition. Windows and Linux
  operators can supervise CLI runs with a group-wide memory ceiling and wall
  deadline. OS containment on macOS and platforms without either backend and
  interruption of blocking file reads in an embedded interpreter remain open.
- One arithmetic operation, string/list allocation, container copy, or host
  iterator callback can consume substantial time or memory between checkpoints.
  Dispatch accounting is not an allocation limit or an OS memory quota.
- The reference `thirst::process.run` adapter checks logical cancellation and
  the run deadline before spawning and while polling child output. It uses a
  private Job Object on Windows and a new process group on POSIX. Windows starts
  the executable suspended and resumes it only after successful job assignment.
  POSIX observes the group leader's exit without reaping it first. Every outcome
  terminates the owned job or signals the process group before reaping the direct
  child. Processes outside the group and aggregate resource quotas require a
  separate isolation boundary.
- Foreign callbacks and blocking I/O are cooperative boundaries. Cancellation
  does not terminate arbitrary Python, interrupt every OS call, or stop work
  independently created by a host callback.
- An ordinary TARL `register_source` callback resolves synchronously and retains
  the current logical run when it calls the interpreter on that thread. A
  trusted callback can instead submit a different, idle interpreter to its own
  host thread pool; that interpreter starts a separate run. The current runtime
  does not propagate descendant quotas through arbitrary host-created threads.
  Trying to enter the already-active interpreter on that foreign thread still
  receives `ExecutionBusyError`.
- TARL evaluation, data-source callbacks, signing, and audit persistence retain
  their own execution behavior. Interpreter checkpoints do not supply a hard
  deadline for all TARL internals or a proof that every internal task has ended.
- Output bytes, total network traffic, DNS/HTTP elapsed time, child processes,
  process descendants, and other OS resources do not yet share one enforced
  per-run quota and containment boundary.
- The interpreter's close operation owns its scheduler. It does not enumerate
  and close every standard-library socket, file, process, or foreign handle, and
  it does not own a borrowed TARL runtime or archive.
- Direct trusted Python access to `.env`, `.executor`, private dispatch methods,
  shared mutable objects, or interpreter internals is outside the public
  execution boundary. For example, `.executor.shutdown()` alone does not mark
  the interpreter closed, and private dispatch outside a logical run has no
  active run counter. Use public entrypoints and `close()` for the documented
  contract; this implementation is not isolation from its embedding Python host.
- Separate host runs and independent interpreter graphs have separate budgets.

## Frontend source limits

The frontend admits up to 1,048,576 raw UTF-8 bytes per source file before
decoding or normalizing newlines. This covers entry files, reference source
imports, lock source verification, formatting and proof commands. Node retains
its 256 KiB per-dependency and locked-read ceiling. Locked imports verify the
original bytes before normalizing newlines.
The standalone lexer applies the same UTF-8 byte ceiling to in-memory source.

The lexer allows 65,536 tokens before EOF, including statement separators.
The parser allows 48 active nested grammar frames. Before recursive downstream
analysis, the frontend checks a maximum of 64 structural levels and 65,536 AST
nodes. A flat operator or member chain can exceed the tree limit even if its
grammar depth stays low. The lexer, parser and checker each stop at the first
attempt to report more than 64 diagnostics in that pass.

Applying a frontend limit produces an E902 diagnostic during analysis and
discards an over-limit parse. Oversized files are rejected during loading. In
either case both hosts reject the source before executing any of its statements.
A reference importer can retain effects that completed before the import. The
formatter and compiler reject the input before replacing their output. The REPL also
checks its accumulated declarations against the AST limits. Use `.clear` to
start a fresh session when the retained declarations reach those limits.

The JavaScript compiler and the strict-build initialization check use the
same syntax traversal as the frontend. Each compiled JavaScript module has
an analysis limit of 5,000 syntax nodes and 100,000 total visits, including
list entries and literal fields. The frontend nesting limit still applies.
The compiler checks those limits before writing the JavaScript artifact.

## Local source import budget

The reference interpreter and Node artifact compiler each allow up to 48
local source import attempts, 12 simultaneously nested imports, and 4 MiB
(4,194,304 bytes) across dependencies in one run or artifact build. The entry
module has its own per-file ceiling. Bundled standard-library imports are
outside the local source count.
The host's lockfile inventory verification is a separate startup step with
per-file limits. The aggregate allowance applies to imports admitted for source
analysis and instantiation.

The remaining byte allowance limits each source read before decoding,
integrity checking, lexing, or parsing. File reads can request one additional
byte to distinguish an exact fit from overflow. Repeated imports consume a
new attempt and the full source size even when Node reuses the parsed source.
The reference interpreter counts each captured source, including additional
reads through stacked native locks. A failed import still uses an attempt,
and captured bytes count even when analysis fails. Trusted embedding lock
adapters own their I/O and contribute the UTF-8 bytes they return for analysis.

The reference budget is shared across child interpreters, cascades, and
same-run reentry. Exceeding it stops the logical run before the refused
dependency executes. The Node compiler or verifier rejects an over-limit graph
before emitting or running an artifact. TARL still authorizes each import,
and earlier reference effects can remain visible. A fresh run or build gets a
fresh allowance.
  Process-wide quotas, authenticated closure/capture provenance, rollback,
  deterministic replay, and equivalent limits for every backend remain open.

These are separate follow-up requirements. They do not negate the observed
ownership and cooperative-stop behavior, and that behavior does not establish
their completion.

## Verification surfaces

The implementation is in `src/utf/thirsty_lang/execution.py`, the interpreter,
CLI entrypoints, and the Gods reference entrypoint. Four focused modules provide
the increment's dedicated regression evidence:

- [Execution ownership](../tests/test_execution_ownership.py): concurrent entry,
  same-thread reentry, copied/stale contexts, cascade beyond pool capacity,
  cancellation ownership, and close behavior.
- [Execution limits](../tests/test_execution_limits.py): exact validation, child
  expression dispatch, finite loops, recursive depth, fake-clock deadlines,
  cancellation through callbacks and governance, sticky composed limits,
  imports, and guest catch/cleanup refusal.
- [Lexical execution scope](../tests/test_lexical_execution_scope.py): defining
  environments across callable forms, caller-shadowed contracts, distinct
  escaped scopes, and constructor/default-initializer controls.
- [Entrypoint lifetime](../tests/test_execution_entrypoint_lifetime.py): resource
  acquisition/teardown, CLI limit forwarding and rejection, REPL behavior, and
  Gods interpreter lifetime.

A focused command for these surfaces is:

```text
.venv/Scripts/python.exe -m pytest tests/test_execution_ownership.py tests/test_execution_limits.py tests/test_lexical_execution_scope.py tests/test_execution_entrypoint_lifetime.py -q
```

This command is not the full-suite or release-equivalent gate. Consult the
[integration record](operations/M4_EXECUTION_CONTROL_VERIFICATION.md) for actual
completed commands, failures and repairs, artifact provenance, and remaining
requirements.
