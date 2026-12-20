# Changelog

All notable changes to Thirsty-Lang are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.9.25] - 2026-12-15

Development commits 231–240 after 0.9.1, ending at `531e1185b5a825a3ae16ac4114d2e9b4d969ea9f`. Local release tag `pypi-v0.9.25`.

The reference and governed Node hosts now share 33 standard modules. Use
`thirst::toml` and `thirst::yaml` for bounded configuration data, and
`thirst::log` and `thirst::test` for governed reporting. Test callbacks
retain their authority and execution limits. Rebuild governed JavaScript
artifacts for these modules and renew their signatures.

JSON contracts now support literal choices, positional array checks and
bounded object work. Task operations preserve opaque handles and pipeline
result types. Standalone stdout shields retain their signed v1 byte order.
Denied reports omit their payload from diagnostics. Operator proofs may
still include policy literals. Assertion errors omit operand values.
Passing a non-callable to `assert_raises` is now a test error. Boolean
and numeric values follow the same comparison rules as guest expressions.

- Check JSON schema const and enum values with exact bounded equality (`6929c8c124aa`)
- Preserve the signed v1 shield byte order for Decimal exports (`1d3e8fcf3034`)
- Validate JSON array positions, distinct entries and match counts on both hosts (`d319962d1093`)
- Charge checked JSON object lookups and member scans against the shared work limit (`d7ca294dac6e`)
- Enforce opaque task operations and preserve pipeline result types (`c97bb05df6ab`)
- Support bounded TOML configuration on the reference and governed Node hosts (`9394cd7f809d`)
- Enforce shared YAML budgets and authority on reference and governed Node hosts (`a64f2252380b`)
- Keep denied log and test messages out of diagnostics without changing policy checks (`f1806d559986`)
- Govern log records on both hosts with exact write authority and audited output (`0b8168f9c91e`)
- Run governed test assertions and audited reports on the reference and Node hosts (`531e1185b5a8`)

## [0.9.24] - 2026-12-15

Development commits 221–230 after 0.9.1, ending at `76a170a8ea344bcab0425ac4af22441d9a0af4ab`. Local release tag `pypi-v0.9.24`.

Use `thirst::grapheme.slice(text, start, stop)` to select whole Unicode 17
grapheme clusters. Both hosts charge the selected UTF-16 units before copying.
Distinct ordered-set results now consume the shared sequence allowance,
including when the allowance is zero. Rebuild governed JavaScript artifacts
with this release and renew their signatures before deployment. The v1
stdout shield retains its original decimal export order so previously
signed shield programs can still be verified.

- Charge distinct ordered set results on both governed hosts (`e8a70662d7f8`)
- Keep syntax trees out of arity diagnostics and verify mixed pipeline choices (`6025ea87bdb1`)
- Check stable fountain constructor calls in declaration scope (`2c77e58a0540`)
- Enforce declared binding types on initialization and captured writes (`e60a37e58ab6`)
- Distinguish stable fountain factories from instances at typed value boundaries (`377cd16d1b94`)
- Reuse the governed Node stdout broker while reauthorizing each publication (`fbbe25ffe316`)
- Bound nested guest stdout and align record and float formatting across hosts (`ead13699feb0`)
- Preserve reference export order for governed Node standard modules (`2fdf44736973`)
- Bind reported language and TARL versions to the imported package (`989b0a403726`)
- Slice Unicode grapheme clusters within shared execution limits on both hosts (`76a170a8ea34`)

## [0.9.23] - 2026-12-12

Development commits 211–220 after 0.9.1, ending at `f0f4acf9b7a66608ab2ee923395d61d0241d8c8e`. Local release tag `pypi-v0.9.23`.

- Enforce ordinary integer and traversal limits in collection sums (`5943813e2c0f`)
- Charge zip, flatten and unique results to the cumulative sequence limit on both hosts (`3a62dc8e4584`)
- Bound dictionary projections and charge each visited constructor pair (`9a20878c591a`)
- Bound sequence conversions and strict UTF-8 results on both governed hosts (`608c6e6b8dbc`)
- Add strict Unicode scalar escapes and preserve executable manual examples (`5d6d070400f9`)
- Enforce cumulative Unicode result limits across reference and Node hosts (`447daed61948`)
- Enforce shared CSV result and execution limits on reference and Node hosts (`e81df3b093b9`)
- Enforce shared JSON result budgets across reference and Node hosts (`7c871e94ee93`)
- Meter TSCG-B frame bytes, decoded text and scan steps on both hosts (`a31bf288fa0c`)
- Reserve fixed-width integer encodings against the shared byte allowance on both hosts (`f0f4acf9b7a6`)

## [0.9.22] - 2026-12-12

Development commits 201–210 after 0.9.1, ending at `d42abe5043ec435d2fc90261ce2c4f9bc964b259`. Local release tag `pypi-v0.9.22`.

- Add exact length, indexing and lazy slices to portable integer ranges (`e01c413cd6f3`)
- Support governed membership and arithmetic range lookup on both hosts (`c095da740758`)
- Unify checked get and pop on both hosts and bound string access (`70a2f72a2b8d`)
- Bound text results across hosts and implement portable field splitting (`2bd0ae24cf18`)
- Implement checked absolute value and stable extrema on both governed hosts (`0d279b45e78f`)
- Bound Unicode comparisons on both hosts and stream Node string ordering (`06be83e1ee71`)
- Meter nested sequence comparisons and bound traversal on both hosts (`3d6315b14a9f`)
- Account for nested comparisons during membership searches on both hosts (`4d7b2545212c`)
- Reserve collection sort results and meter stable merges on both hosts (`99d0fa85836c`)
- Bound eager collection transforms and preserve callback input on both hosts (`d42abe5043ec`)

## [0.9.21] - 2026-12-12

Development commits 191–200 after 0.9.1, ending at `93c639d2a15dd64b0265cb8fc88e828eca1f8135`. Local release tag `pypi-v0.9.21`.

- Align bounded immutable set membership and collection display across governed hosts (`c4efaa91dac2`)
- Support immutable dictionary keys and typed aliases on both governed hosts (`a5f6253c661c`)
- Preserve enum identity in typed dictionaries and collections on both hosts (`338480a4c010`)
- Check ordered set annotations and nested member contracts across both hosts (`efcbd8a0600d`)
- Support structural set lookups and preserve original signed zero on Node (`085c7ea26203`)
- Preserve the last UTF 101 manual when PDF serialization fails (`6a3118997914`)
- Add typed ordered set comprehensions to the reference and governed Node hosts (`43c0ad2b4182`)
- Charge nested and imported comprehension projections to one run budget (`4f60605debc2`)
- Charge repeated and joined native sequences to a shared run allowance (`0d550a988b2b`)
- Reserve clipped sequence slices on the reference and governed Node hosts (`93c639d2a15d`)

## [0.9.20] - 2026-12-12

Development commits 181–190 after 0.9.1, ending at `b78df13508d7747788e6ba3ad9ee7b0e212c2681`. Local release tag `pypi-v0.9.20`.

- Check typed reservoirs with native DNS tasks (`efe689da14c8`)
- Repair manual links and update locked package troubleshooting (`e417c32b3798`)
- Check dictionary order and shared collections at governed call boundaries (`1b5b222b6598`)
- Lower flood, drip and evaporate through checked Node instructions (`9cea26aaafb1`)
- Lower immutable source symbols on governed Node (`334b51139c91`)
- Add governed dictionary views and nonmutating updates on Node (`bb3da05894d8`)
- Implement ordered set algebra and stable uniqueness with bounded traversal (`ec08025fd426`)
- Run portable filter and reduce callbacks under the caller's effect bounds (`dc0fa7d8ccc5`)
- Bound zip cell allocation and flatten shared and cyclic inputs iteratively (`e35965a14497`)
- Ship a schema-checked permission report with a restricted console policy (`b78df13508d7`)

## [0.9.19] - 2026-12-12

Development commits 171–180 after 0.9.1, ending at `0bcc0a9ff56194b46ee212d83a409e25b779ccda`. Local release tag `pypi-v0.9.19`.

- Add governed asynchronous HTTPS tasks (`3294ff4cff69`)
- Add shared governed task operations (`321ce8431c6e`)
- Add governed task group waiting (`ebcc3a95005c`)
- Add governed all-task group waiting (`732d925a6302`)
- Add governed HTTPS response streams (`c2753466535d`)
- Enforce run-wide network budgets (`863b50dc34de`)
- Bound native integer arithmetic on both hosts (`8006ed050778`)
- Contain Windows language runs with kernel process limits (`bc380a5668de`)
- Contain Linux language runs in cgroup v2 services (`0d53d8db7553`)
- Bind retained reference source calls to live import locks (`0bcc0a9ff561`)

The release also carries the V0.9.18 test correction for native DNS tasks in
typed collections. It changes no runtime behavior.

## [0.9.18] - 2026-12-11

Development commits 161–170 after 0.9.1, ending at `8ff3d4c077e2beaa0fb85413661041ed7f76f698`. Local release tag `pypi-v0.9.18`.

- Enforce a cumulative guest file input budget (`6259ca8cd361`)
- Add bounded composable JSON schemas (`1de5e92c5b3a`)
- Add portable HTTP URL components (`4295ae5e48f3`)
- Add governed portable DNS address lookup (`273be1c278dd`)
- Add governed portable HTTPS retrieval (`b575f65da572`)
- Add governed portable HTTPS submission (`abf01dcf9557`)
- Add governed portable UTF-8 file line streams (`8f1bb539f8b3`)
- Add governed lazy stream operators (`c5a2dad54a94`)
- Reuse the verified Node private data broker (`41ae87897425`)
- Add governed asynchronous DNS tasks (`8ff3d4c077e2`)

## [0.9.17] - 2026-12-11

Development commits 151–160 after 0.9.1, ending at `b2f281c70582472035b6da8037e823e98bc4c9b3`. Local release tag `pypi-v0.9.17`.

- Infer lambda results from checked completion paths (`cc8f293a8a61`)
- Infer parameters at direct anonymous function calls (`ab51ba8a7e1c`)
- Report guest source locations for runtime errors (`fc1e1dcf2155`)
- Budget JavaScript analysis by syntax nodes and traversal work (`831d8f93e747`)
- Enforce a cumulative guest file output budget (`6ed174b24404`)
- Preserve comments and scope when formatting source (`ebd87162f181`)
- Add source breakpoints and stepping to the reference debugger (`d70eab7febba`)
- Add source debugging to governed Node execution (`bcf38e70ec31`)
- Add portable Unicode casing profiles (`f0ef4e619e11`)
- Add portable IANA time zone conversion (`b2f281c70582`)

## [0.9.16] - 2026-12-11

Development commits 141–150 after 0.9.1, ending at `b190184f0ba0d381c715176690cd581372453a92`. Local release tag `pypi-v0.9.16`.

- Restore CI conformance for the REPL and audited examples (`3e478fbeb56b`)
- Lower governed data construction from checked instructions (`04d413ec579c`)
- Bound cumulative governed stdin on the reference and Node hosts (`1484026eb36f`)
- Check portable sequence concatenation before allocation (`ec495c8ddca1`)
- Make governed reservoir operations portable and capacity bounded (`b79675beba68`)
- Enforce host-selected comprehension entry limits (`ec57abda1eec`)
- Bound native dictionary insertion and construction (`7ea6092f6831`)
- Cancel governed reference child processes before returning (`cededc082e33`)
- Terminate owned reference subprocess groups on exit (`c4684eade025`)
- Add portable positional tuple type contracts (`b190184f0ba0`)

## [0.9.15] - 2026-12-11

Development commits 131–140 after 0.9.1, ending at `f2e67d9470e3ccdf9f4918eb4d85f67b314bb735`. Local release tag `pypi-v0.9.15`.

- Lower governed Node invocations from checked instructions (`52cc5c2762b7`)
- Lower governed Node branches and loops from checked instructions (`3500a11b0f91`)
- Lower governed Node returns and recovery from checked instructions (`00877d6d8c49`)
- Lower governed Node binding writes from checked instructions (`bd77334693af`)
- Support nominal fountain instance annotations on both hosts (`9e53f7f3fcb9`)
- Support nominal fountain predicates on both hosts (`59e854696b2a`)
- Lower governed Node operators and predicates from checked instructions (`198515058c7a`)
- Lower governed Node collection operations from checked instructions (`cff5d4f2f2c8`)
- Restore full-package static type checking (`08ddea6a5f6d`)
- Restore the full Ruff gate for portable test fixtures (`f2e67d9470e3`)

Release verification also corrects the shipped Thirst of Gods example and its audit and REPL test fixtures. These corrections leave the runtime implementation at the listed development boundary.

## [0.9.14] - 2026-12-11

Development commits 121–130 after 0.9.1, ending at `92abe4498581fc847bd45ada0ec804001d4e2d06`. Local release tag `pypi-v0.9.14`.

- Add portable runtime type tests and immutable branch narrowing (`7c0ddd535ee4`)
- Add governed positioned binary file reads (`7bef6b52f159`)
- Add suspended fountain generator methods (`69cd2e7de497`)
- Compile governed fountain classes for Node (`3f811cd8c24e`)
- Add a governed fountain iteration protocol (`c5460b62c453`)
- Resolve and run locked catalog packages offline (`93492196ed4d`)
- Verify signed catalog packages with pinned publishers (`921b97543795`)
- Fetch signed catalog sources from an HTTPS mirror (`d299e0f3f253`)
- Lower governed Node contracts from checked module facts (`af8a2da13a7d`)
- Lower console and import effects from checked instructions (`92abe4498581`)

## [0.9.13] - 2026-12-04

Development commits 111–120 after 0.9.1, ending at `6276b8e1110dcdded4719b73d89b7ccbe3683c39`. Local release tag `pypi-v0.9.13`.

- Add portable Unicode 17 grapheme segmentation (`0890db68b29b`)
- Enforce portable callable type annotations (`3c1eb95e7b7d`)
- Add portable fixed-width binary integer codecs (`e9fd141cbea7`)
- Enable portable read-only interface implementations (`1583581dbef7`)
- Add portable exhaustive enum matches (`566305f86fbc`)
- Add portable typed enum payloads (`4c66e53ddfe0`)
- Add reusable parameterized type aliases (`3a26ac484618`)
- Add exact governed decimal statistics (`d6ce9a17ad43`)
- Add a Thirsty source language server (`1b1317810e99`)
- Connect UTF editors to the Thirsty source server (`6276b8e1110d`)

## [0.9.12] - 2026-12-04

Development commits 101–110 after 0.9.1, ending at `b556764b23a648b29b7d12cb70676b93d14fe60c`. Local release tag `pypi-v0.9.12`.

- Support awaited cascade values on governed Node (`24d5338037e6`)
- Support portable morph declarations on governed Node (`8843496142c4`)
- Authorize opaque shield input release to a named recipient (`430db991e91e`)
- Enqueue authenticated shield incident reports for review (`2830a00a817c`)
- Capture governed read-only shield files for the data report (`821147f8918d`)
- Compare shield disclosure policy changes with replayable witnesses (`489514898040`)
- Authorize exact draft promotion in a disposable source store (`650f299b764b`)
- Authenticate signed governed Node build artifacts (`472085f754c4`)
- Require operator approval for Node release channels (`e554826a045a`)
- Suspend and explicitly resume Node release admission (`b556764b23a6`)

## [0.9.11] - 2026-12-04

Development commits 91–100 after 0.9.1, ending at `69bc28d34b94240b5a92cf6b8d8936e8a8e16900`. Local release tag `pypi-v0.9.11`.

- Enforce typed immutable tuple contracts (`a7cea015683c`)
- Project immutable tuples into governed call proofs (`bbe5ef44af5d`)
- Verify archived binary data inside tuples (`7f21e00cc6cb`)
- Support chained comprehension clauses on both hosts (`4f8c4c63804e`)
- Type-check local source module closures (`eb05fcd88037`)
- Enforce dependency types in governed Node builds (`6e57ad6394e4`)
- Keep local source module exports read-only on both hosts (`04826b763c7e`)
- Compile pipes and pipelines through governed Node calls (`ce829292228f`)
- Make guarded expressions portable and preserve their grouping (`c3f581422471`)
- Support governed combine operators across both hosts (`69bc28d34b94`)

## [0.9.10] - 2026-12-04

Development commits 81–90 after 0.9.1, ending at `d8bcf2a06cac4a80fdc57538eb8dc291b9e728ce`. Local release tag `pypi-v0.9.10`.

- Add bounded portable CSV records (`b22198424133`)
- Bound cumulative guest stdout across both hosts (`d944268dbf54`)
- Bound source admission and frontend analysis (`12ec012273cd`)
- Bound aggregate local source imports (`e9ab22de2f1b`)
- Add portable bounded SQLite snapshot queries (`507c6b1ee05c`)
- Add portable bounded crypto primitives (`891f81918529`)
- Enforce first-class Bytes type contracts (`8ea551ac134c`)
- Bind governed binary values to TARL call proofs (`85d5ef493ecd`)
- Verify archived binary TARL admission offline (`9a6366aef625`)
- Authenticate TARL audit checkpoints with Ed25519 (`d8bcf2a06cac`)

## [0.9.9] - 2026-12-04

Development commits 71–80 after 0.9.1, ending at `b9e95b49605eb5caec70f7e288aee4264d147ddb`. Local release tag `pypi-v0.9.9`.

- Bind audited decisions to governed launches (`2b14006d1e04`)
- Bind audited decisions to checked source imports (`aeed301795f5`)
- Record governed stdout intents and host outcomes (`a51146d13d0a`)
- Record atomic file publication intents and outcomes (`2962f331a637`)
- Support anonymous suspended generators on both hosts (`69e0742f25f1`)
- Expose portable TSCG-B text frames on governed Node (`b74225d54edb`)
- Add governed binary file reads and atomic writes (`6614e3067e51`)
- Add portable guarded single-entry file removal (`67f765685637`)
- Enforce governed function contracts on Node (`a9884c946f1a`)
- Bind explicit Node schemas and support typed optional TARL fields (`b9e95b49605e`)

## [0.9.8] - 2026-12-04

Development commits 61–70 after 0.9.1, ending at `ce22e7fc449369ff83242990f5349ec1fa02a1d9`. Local release tag `pypi-v0.9.8`.

- Require durable audit for shield run generations (`78c9aaed379c`)
- Add portable Unicode text normalization (`ab16a61a38e6`)
- Add schema-checked JSON decoding on both hosts (`090807b38483`)
- Add exact Decimal summaries on both hosts (`27e2b597f9db`)
- Port the pathname library to governed Node (`037e6f2058c6`)
- Restore the release type check (`facec6f8c831`)
- Verify guarded directory creation stays silent (`87206e2e0e29`)
- Add guarded directory creation to Node (`7e13744f2f2f`)
- Qualify the local release and installed governance paths (`24e02035f746`)
- Add durable audit to governed Node runs (`ce22e7fc4493`)

## [0.9.7] - 2026-12-04

Development commits 51–60 after 0.9.1, ending at `09006ea7b4a9f1bb4fc4a5e507b3ccf70cf85b2d`. Local release tag `pypi-v0.9.7`.

- Bind guarded metadata to its authorized file path (`1750b73c53b0`)
- Bind guarded in-place writes to their authorized destination (`1e07892821b6`)
- Add governed file metadata to Node (`f9851d09b2cd`)
- Authorize each directory in guarded recursive mkdir (`949faf3cf97a`)
- Bind guarded removal to the authorized directory entry (`3ec3930e137d`)
- Require explicit stdout in governed batch runs (`c0e3aae81b48`)
- Add explicit optional Boolean checks to TARL (`eea8647170fe`)
- Analyze optional Boolean TARL policies (`48bc6f98faed`)
- Report Node shield transport failures (`2086fcdddd0a`)
- Bind shield grants to recoverable run generations (`09006ea7b4a9`)

## [0.9.6] - 2026-12-04

Development commits 41–50 after 0.9.1, ending at `68c8e80bc5fd78d8efb9bbd9054e321ca2e36343`. Local release tag `pypi-v0.9.6`.

- Port times loops to governed Node (`acf30eb92799`)
- Add governed standard input (`6f417808d250`)
- Interrupt blocked reference stdin pipe reads (`d90b3391fdf9`)
- Add governed lazy producers to both hosts (`21319364427c`)
- Enforce typed lazy producer items on both hosts (`078c84f63dad`)
- Add suspended governed generator bodies (`f2d554577573`)
- Close suspended generators under live governance (`5e2389e3831b`)
- Bind guarded reads to the authorized file name (`3625825171e3`)
- Bind atomic output authorization to its destination (`b00d4b11d1b6`)
- Open guarded imports through their authorized source path (`68c8e80bc5fd`)

## [0.9.5] - 2026-12-04

Development commits 31–40 after 0.9.1, ending at `29847b2aca1804fd169e641ddddc11ea01eeff0f`. Local release tag `pypi-v0.9.5`.

- Support named closures on governed Node (`8b66d6bf3502`)
- Support typed anonymous functions on governed Node (`7a5f260473b6`)
- Track definite assignment for delayed typed bindings (`a58fd64502ef`)
- Enforce declared types at named function boundaries (`ae2e5394c489`)
- Reject unresolved type annotations in checked source (`ff259e5c1a70`)
- Preserve cascade expressions in Thirst of Gods conversion (`6ff961d1bc79`)
- Add governed reservoir comprehensions (`9710b858c143`)
- Add governed dictionary comprehensions (`76a04245889a`)
- Add portable governed integer ranges (`ae8f7173812b`)
- Add structured loop control (`29847b2aca18`)

## [0.9.4] - 2026-12-04

Development commits 21–30 after 0.9.1, ending at `9dee0f7b2721aaf6515adf7db2faed964ae3b22d`. Local release tag `pypi-v0.9.4`.

- Add portable exact Decimal values on both hosts (`a40de016240c`)
- Add portable calendar and governed clock tools (`b607fce86553`)
- Add exact function effect bounds on both hosts (`13797f758b27`)
- Add governed portable Unicode text tools (`5e8d652f6986`)
- Support checked optional values on governed Node (`e794ff2f77a9`)
- Add typed recoverable Result values on both hosts (`334b7ac2c7b0`)
- Add portable named argument binding (`f1a938c82e3f`)
- Add effect-free per-call parameter defaults (`2737a85a50f8`)
- Refine stable optional and Result types in branches (`2dde0fd2f366`)
- Carry type facts through guard-clause continuations (`9dee0f7b2721`)

## [0.9.3] - 2026-12-04

Development commits 11–20 after 0.9.1, ending at `68f32d7462ef137a798d892c858153171f2eb034`. Local release tag `pypi-v0.9.3`.

- Add governed Node standard-library imports (`dff6dd354120`)
- Add governed Node file and environment input (`0f8de0dc84e4`)
- Bound ordinary governed Node execution (`2b81bfb5c041`)
- Support portable slices in governed Node (`b829caad0d85`)
- Add immutable tuple and byte sequences to governed Node (`0ad579e1a324`)
- Add governed recovery with terminal denial and stop (`fb5b678fb8f2`)
- Add checked structs and enums to governed Node (`04c0f914f6c9`)
- Compile and govern local source modules on Node (`865b14acea25`)
- Bind governed Node artifacts to verified project locks (`69ba6efbcd59`)
- Add governed atomic UTF-8 file output on both hosts (`68f32d7462ef`)

## [0.9.2] - 2026-12-04

Development commits 1–10 after 0.9.1, ending at `492ea06f3c7db9159621dc309642101ad3c7994d`. Local release tag `pypi-v0.9.2`.

- Add a TARL-mediated Chimera perimeter and BubbleGum reveal (`971f5f36e3cb`)
- Track live shield policy refusals and stop shared admission at a limit (`93061b37a9b9`)
- Refresh the development manual for shield refusal limits (`b68150b7d524`)
- Persist signed stdout grant spends across shield hosts and restarts (`c3bbf3264920`)
- Archive recovered V0.9.0 release alignment records (`0167008477da`)
- Port UTF editor extension into language development (`377d5b0fcadb`)
- Preview verified binary TSCG-B frames in the editor (`3cbfa6305e9c`)
- Add independent operator stop for shield dispatch (`dafa21d52d47`)
- Support governed nested dictionaries on Node (`ee22563cbd7b`)
- Add portable governed control flow on Node (`492ea06f3c7d`)

## [0.9.1] - 2026-11-18

### Changes that can affect existing programs

- The CLI, REPL and embedding interpreter require governance by default. Programs that previously relied on implicit I/O or imports must supply an allowing TARL policy and authority. A trusted host can select `--unsafe-core` for compatible source. An explicit governed module still requires governance.
- The checker rejects Boolean arithmetic and incompatible writable collection annotations. Runtime checks follow typed list and dictionary aliases through guest calls and reject an invalid mutation before it changes the collection. Strict mode requires initialized bindings. Pure mode carries its effect restrictions through aliases and callbacks.
- Reference execution uses finite cooperative step, deadline and call-depth limits. Embedders can configure these limits. Shadow semantic evidence from earlier engine versions may require reanalysis.

### Language and hosts

- Sequence indexing and slicing, callable variance, constructor identity and awaited cascade results now have explicit checker and interpreter contracts. The wheel includes the data-report example.
- `thirsty build app.thirsty --target js --policy policy.tarl` and `thirsty run-js app.js --policy policy.tarl --authority reader` use the installed Node host for its supported language subset. The launcher checks the artifact against adjacent source and the host's policy. Stdout requires an allowing broker decision.
- A standalone governed `shield` can publish one fixed UTF-8 record per host run under a matching, expiring Ed25519 credential and policy. Descendants share the allowance. A holder can surrender its lineage and the host can stop further dispatch. An ambiguous write consumes the allowance.
- `thirst::tscgb.encode` and `decode` expose the local TSCG-B v1 text-frame codec. It verifies lengths, flags, checksums and UTF-8. Base-23 opcode encoding now uses two digits per byte. Earlier ambiguous one-digit control-byte sequences require the original input to recover.
- The UTF 101 manual is included in the wheel under `share/doc/thirsty-lang/Thirsty-Lang-UTF-101.pdf`. [Download the 0.9.1 PDF](https://github.com/IAmSoThirsty/Thirsty-lang/releases/download/pypi-v0.9.1/Thirsty-Lang-UTF-101.pdf).

## [0.9.0] - 2026-09-06

Prepared release. Publication and remote artifact identity require separate
release verification.

### Priority corrections and general-purpose foundation

- Preserve free-variable identity and grouping in Shadow/TSCG evidence; fix
  symbolic numeric assumptions and replace unbounded sampling with a bounded
  AST evaluator. Shadow admission engine is 0.2.0; old semantic methods require
  reanalysis, while explicitly historical verification checks integrity only.
- Propagate import restrictions and live authority state, recheck credential
  expiry/revocation at effects, enforce pure calls across aliases/callbacks,
  and preserve denial identity and lexical scope during failures.
- Fix duplicate optimized execution, short-circuit ordinary language logic,
  checker traversal, and reserved declarations that previously did nothing.
- Implement nominal enums, typed structs, dictionaries, immutable tuple/bytes
  helpers, collection operations, and a tested JSON report application.
- Implement real bounded TCP/UDP, read-only SQLite authorization, correct
  HMAC/Ed25519, explicit serialization limits, and meaningful builtin errors.
- Replace label hashes with content-bound lockfile v2; legacy locks require
  explicit regeneration. Remote registry resolution remains unavailable.
- Reject unsupported build semantics before emitting an artifact. JS and LLVM
  remain explicit subsets; browser execution checks pinned source identity.
- Require actual audit persistence when configured, serialize concurrent chain
  appends, and expose `--audit-db` / `--require-audit` on governed CLI runs.
- Align active context docs with dotted/nested normalization and preserve
  historical release evidence below. Add the correction/milestone register;
  robotics and swarms remain deferred by user direction.

### Documentation

- Reconciled README, security, governance, deployment, contribution, signing,
  Docker, shipping, status, threat-model, whitepaper, specification, grammar,
  and continuity guidance with the released 0.8.6 behavior and receipts.
- Added `docs/THIRSTY_LANG_UTF_101.md` as the integrated canonical source and a
  reproducible `output/pdf/Thirsty-Lang-UTF-101.pdf` single-file edition with a
  checked source manifest, bookmarks, table of contents, and validation tooling.
- Distinguished proof records from signed proofs and explicit durable audit
  configuration; removed claims that hardened mode automatically provisions an
  audit archive.
- Made GHCR 0.8.6 the authoritative container source and marked the stale
  Docker Hub 0.8.1 image as historical and unsuitable for the repaired release.
- Reframed OpenPGP wheel signatures as optional out-of-band artifacts because
  PyPI ignores PGP signatures, and documented Trusted Publishing as a future
  OIDC/attestation migration rather than a property of 0.8.6.

### Fixed

- Corrected the Docker workflow summary so it prints a Docker Hub pull command
  only when Docker Hub credentials actually enabled that publication leg.
- Repaired Compose `build-js` to compile a real example into the writable
  `dist/` mount, repaired `fmt` to pass source files instead of a directory, and
  removed the obsolete top-level Compose version field.
- Updated the embedded `thirsty docs` page to report the installed package
  version, identify the TARL LSP, enumerate all companion CLIs, and link the
  canonical manual.
- Added `pypi-v*` tags and explicit manual dispatch with version guards to the
  token-authenticated release workflow. Python 3.11/3.12 full-suite validation
  includes the documentation artifact contract; wheel source-identity and
  installed-wheel smoke checks run before publication.

## [0.8.6] - 2026-08-02

### Security

- Established nested JSON objects as the authoritative context representation
  for dotted TARL paths. Flat dotted keys, duplicate keys, and mixed flat/nested
  representations now fail closed instead of being normalized silently.
- Preserved context resolution as typed internal states (`RESOLVED`, `MISSING`,
  `TYPE_ERROR`, and `REPRESENTATION_CONFLICT`) so unresolved or malformed values
  cannot enter ordinary boolean algebra or comparisons.
- Restricted contexts and registered sources to finite JSON values, and enforced
  strict type algebra for boolean operators, comparisons, membership,
  arithmetic, and safe functions. Python-specific coercions can no longer turn
  invalid context into an `ALLOW` condition.
- Made boolean and quantifier validation eager: both operands of `and`/`or` and
  every supplied `ALL`/`ANY` element are checked, so a decisive value cannot
  hide an unresolved or malformed value elsewhere in the expression. Empty
  quantifier collections now fail closed instead of authorizing vacuously.
- Made comparisons type-strict: integers and floats interoperate, while strings
  never coerce to numbers. Non-finite numeric operands/results fail closed, and
  the `__tarl_*` namespace is reserved against quantifier-binder shadowing.
- Bound positive proofs to the schema-validation result and the exact original,
  canonical, and evaluated context representations, including representation,
  normalization, version, and conflict metadata.
- Made a raw `ALLOW` inadmissible to load-bearing broker or governed-runtime
  consumers unless a passed explicit or complete derived schema is proof-bound.
- Preserved registered-source injection as an explicit transformation: callers
  cannot provide reserved `source:*` fields, and verification requires both the
  original and evaluated contexts while permitting only source-field additions.
- Made explicit schema parsing strict: duplicate or conflicting representation
  metadata, silent normalization, coercive field metadata, duplicate fields,
  unknown kinds, and `on_violation: ALLOW` are rejected.
- Derived and proof-bound a fresh schema for each differing `policy_text`
  override when the runtime schema is derived; incomplete override derivation
  now fails closed instead of reusing the base policy's schema.
- Hardened quorum promotion so an `ESCALATE` can advance only after independent
  cryptographic verification of a signed proof against the exact policy and a
  passed authoritative schema. Resolution now requires the exact original
  request context, an explicit timezone-aware trusted clock, and verifier
  freshness and replay enforcement; registered-source proofs also require the
  exact evaluated context. Distinct approver signatures bind the digest of the
  complete proof artifact, and time-bound promotion preserves and verifies its
  signed expiry.
- Removed every trusted-time fallback after a clock has been configured. A
  missing, malformed, naive, or failing trusted clock now produces an explicit
  fail-closed denial; signed-time assertions and CLI `--now` values must carry
  a timezone. CLI evaluation requires `--now` for policy windows, time-bound
  verdicts, `CURRENT_*`, and `ELAPSED_SINCE`.
- Made temporal authority explicit and fail-closed. Malformed policy dates,
  rule/succession durations, and expiry verdicts are rejected; `on_expiry`
  cannot grant `ALLOW`; `valid_until` is an exclusive cutoff; and every matched
  decision/proof expires at the earlier of its rule duration or effective
  policy cutoff. Independent verification and quorum promotion derive and
  enforce that same bound.
- Hardened `TarlDecision.is_expired()` so malformed or timezone-naive expiry
  values are treated as expired, never as evidence of continuing authority.
- Canonicalized proof-signature encoding and changed replay identity to bind the
  complete signed proof semantics, signing key, algorithm, and decoded
  signature bytes. Alternate hexadecimal spellings can no longer evade
  in-memory or durable single-use enforcement; durable stores retain legacy-ID
  compatibility across upgrade.
- Added a permanent cross-surface regression matrix covering direct `SafeExpr`,
  policy evaluation, runtime and CLI paths, schema validation, proof obligation
  generation, proof creation/verification, and governed execution.

### Changed

- Documented the current GitHub `release` environment and scoped PyPI API-token
  authentication used by the release workflow.
- Added tagged-commit validation before publication: tag/package version match,
  Ruff, mypy, and the full suite with a 90 percent coverage floor.
- Added package smoke coverage for all seven installed console entry points,
  including `tarl-lsp --help` and `--version` metadata.
- Verified the published release from a clean PyPI install and published the
  multi-architecture GHCR image for `linux/amd64` and `linux/arm64`.

## [0.8.5] - 2026-07-22

### Fixed
- Repaired PyPI publishing through the GitHub Actions `release` environment and
  its scoped API-token secret after the OIDC publisher path was unavailable.
- Added a release metadata check before PyPI upload so invalid distributions fail
  before publish.

## [0.8.4] - 2026-07-22

### Fixed
- Pinned GitHub Actions workflows to full-length commit SHAs so the repository's
  Actions policy allows CI, release, and Docker workflows to start.
- Updated Docker workflow action pins to current major versions and verified the
  multi-architecture GHCR publish workflow on `master`.
- Refreshed package metadata, README badges, Docker labels, signing notes, and
  release docs to point at `IAmSoThirsty/Thirsty-lang`.
- Added line-ending policy for Docker helper scripts so Bash and Windows batch
  helpers remain usable on their native platforms.

## [0.8.3] - 2026-07-15

### Added
- `docs/FEATURES.md` — a features reference and capability matrix for the
  Thirsty-Lang family, merged from the `docs/features-whitepaper` branch.

### Changed
- Consolidated all work onto `master`. The 11 feature/fix/chore/harden branches
  were merged (where they carried unique work) or folded in and removed; the
  repository now ships a single `master` branch with full history.

## [0.8.1] - 2026-06-29

### Fixed — Adversarial peer-review findings (core language)

Three reproduced defects from an independent 0.8.0 review. Governance code and
the governance posture are unchanged; these are core lexer/parser/checker/
interpreter fixes with coverage in `tests/test_review_0_8_1.py`.

- **Subscript indexing.** `reservoir[i]` now parses to a real `Subscript` node
  and indexes lists (with bounds errors), dicts, and strings — and is a valid
  assignment target (`xs[0] = v`). Previously the parser had no postfix `[`
  handler and silently misparsed `xs[1]` as the whole reservoir followed by an
  orphan literal, with no diagnostic.
- **Un-annotated return types.** A function without a `-> type` now defaults to
  the gradual `Any` return, not `Void`, so a value-returning un-annotated
  function (e.g. the `thirsty new` scaffold) flows into typed operators and
  self-recursion type-checks instead of false-erroring (`E022`).
- **Combine operator soundness.** `^`/`||` now require **both** operands to be
  bool — a mixed `bool ⊕ non-bool` is rejected statically and no longer coerces
  at runtime (this was a governance **fail-open**: a malformed `requires`
  predicate could authorize a call). An unsupported combine raises instead of
  silently dropping the left operand. `^` remains documented as **conjunction
  (AND), not XOR**.

## [0.8.0] - 2026-06-29

### Added — Core language features

Three previously-documented-but-unimplemented control-flow/value forms now
work end-to-end (lexer → parser → checker → interpreter → formatter), with
coverage in `tests/test_new_language_features.py`.

- **`times N { ... }` loop.** Repeats the body `N` times; the count is any
  integer expression. `return` propagates out of the loop.
- **C-style `refill(init; cond; step) { ... }` loop.** Joins the existing
  `refill (cond)` (while) and `refill (x in xs)` (for-each) forms. A `drink`/
  `let` initializer's loop counter is implicitly mutable (no `mut` needed).
  Desugars to an init statement plus a while loop.
- **Anonymous functions (lambdas).** `glass(params) [-> type] { body }` is now
  a first-class expression — assignable, passable to higher-order stdlib
  functions (`thirst::collections` map/filter/reduce), and closes over its
  defining scope.

## [0.7.1] - 2026-06-29

### Fixed — Core language correctness

Tier-1 features that were documented but broken at runtime now work. The
governance layers (T.A.R.L., Shadow Thirst, capability broker, threat-model
suite) are unchanged. New regression coverage lives in
`tests/test_language_fixes.py`.

- **Recursion.** Self- and mutual recursion no longer fail the checker's arity
  analysis (E030). The semantic-analysis hoist pass now registers each
  function's real signature before any body is checked, so forward references
  and recursive calls see the correct arity.
- **Object orientation (`this`).** The parser now accepts the `this` keyword,
  and method dispatch binds the receiver in the call scope. Member assignment
  (`this.field = …` / `obj.field = …`) works. Both the `this` keyword and an
  explicit leading `self`/`this` parameter are supported.
- **Fountain field defaults.** `drink count: Int = 0` (with or without the
  `drink` prefix) is initialized at construction instead of being silently
  dropped.
- **Closures.** Nested functions capture their defining (lexical) scope rather
  than the scope active at call time.
- **Pipe operator.** `|>` now lexes as a single token (bare `|` remains the
  same operator).
- **Error binding.** `error (name) { … }` binds the thrown value inside the
  spillage handler.

## [0.7.0] - 2026-06-28

### Added — Production-deployment readiness

Closes the three operational gaps the 0.6.0 whitepaper left to the embedder, so
the reference runtime can be deployed for governed execution in-tree rather than
only as a release candidate. All additions are opt-in and backward compatible.

- **Unified capability mediation.** The in-language capability gate now delegates
  policy evaluation to a `CapabilityBroker` built from the interpreter's runtime,
  authority, hardened posture, and path guard — the same broker the
  out-of-language adapters (FFI, MCP/tool, subprocess) use. One enforcement path,
  not two (mandatory invariant #7, "no adapter side doors").
- **Filesystem confinement.** `Interpreter.set_path_guard(roots)` routes governed
  `thirst::fs` targets through `broker.require_path`, so traversal/symlink
  escapes fail closed before the effect (C042).
- **Durable cross-process state.** New `utf.tarl.durable` adds a SQLite-backed
  `DurableReplayGuard` (single-use enforcement that survives restarts and is
  shared across processes) and a `RevocationStore` (durable revoked-policy-hash
  set). `TarlAuditArchive.verify_chain(expected_head=...)` detects suffix
  rewrite/truncation against a trusted external checkpoint.
- **Deployment key management.** New `utf.tarl.keystore` defines a versioned
  on-disk Ed25519 key format (private files written `0600`) with
  `generate()`/`load()`. `tarl keygen` mints keys for the three trust roots;
  file-based key flags (`tarl verify --ed25519-key-file`, `thirsty run
  --authority-key-file/--sign-proofs-file`) replace passing seeds as hex on argv
  (the hex flags remain but are deprecated). Repeatable verification keys support
  rotation.
- **CLI.** `tarl keygen`, `tarl revoke (<hash> | --list | --remove)`,
  `tarl audit checkpoint`, and `--checkpoint` on `tarl audit verify-chain`.
- **Docs.** New `docs/PRODUCTION_DEPLOYMENT.md` checklist; whitepaper §8/§9
  updated to reflect the closed gaps. CI gains a `production-acceptance` job.

## [0.6.0] - 2026-06-27

### Added — Hardened-runtime acceptance bar (C022–C050)

Closes the remaining critical/high threat-model challenges so the governed
runtime meets its own hardened-runtime acceptance bar. All new behavior is
opt-in and backward compatible.

- **Authority provenance (C027–C028)** — `utf.tarl.authority`: Ed25519-signed
  `AuthorityClaim` minted by an `AuthorityIssuer` and checked by an
  `AuthorityVerifier`. `Interpreter.set_hardened()` fails closed unless the
  authority is authenticated *and* the runtime signs proofs with Ed25519. A bare
  `--authority` string grants nothing in hardened mode. New `thirsty run` flags:
  `--hardened`, `--authority-token`, `--authority-key`, `--sign-proofs`.
- **Context schema validation (C045–C046)** — `utf.tarl.schema.ContextSchema`;
  `TarlRuntime.set_context_schema` fails closed on missing/type-confused fields
  before any rule runs.
- **Replay/freshness/revocation (C023–C024)** — `ProofVerifier` gains
  `expected_context`, `max_age_seconds`, `revoked_policy_hashes`, and a
  `ReplayGuard`. `tarl verify` gains `--max-age` and `--revoked-policy-hash`.
- **Tamper-evident audit (C022/C026/C049)** — `TarlAuditArchive` hash-links every
  record; `verify_chain()` detects edits, deletions, and reordering. New
  `tarl audit verify-chain`.
- **Capability broker (C033/C040/C041)** — `utf.tarl.broker.CapabilityBroker`:
  one fail-closed mediation point for FFI/native, subprocess, file, network, and
  MCP/agent tool adapters, with `require_path` confining filesystem targets.
- **Fail-closed under failure (C037–C038)** — evaluator errors surface as
  non-swallowable governance denials; `TarlRuntime.set_require_audit` downgrades
  to DENY when a required proof cannot persist.
- **Path confinement (C042)** — `utf.tarl.pathguard.PathGuard` confines canonical
  (symlink-resolved) paths to allowed roots.
- **Trusted clock (C043)** — `utf.tarl.clock`: `TimeAuthority`/`TrustedClock`;
  `TarlRuntime.set_clock` evaluates temporal windows against verified signed time.
- **Policy lint + quorum (C039/C050)** — `utf.tarl.linter.lint_policy`
  (`tarl lint`) flags broad/ungated ALLOW; `utf.tarl.escalation.QuorumResolver`
  upgrades ESCALATE to ALLOW only on distinct signed approvals.
- CI now runs `mypy -p utf` as a type gate.

### Added — Offensive threat model

- Added `docs/THREAT_MODEL.md`, an offensive adversary model and challenge
  catalog for using Thirsty-Lang as a governance AI substrate. The catalog maps
  current proof/gate behavior to evidence and marks replay, downgrade,
  filesystem, network, subprocess, FFI, agent-tool, archive-tamper, and context
  poisoning defenses as required hardening work where not yet implemented.
- Linked the threat model from `SECURITY.md`.

### Added — Non-repudiable proof signatures

- `TarlRuntime.set_ed25519_signing_key()` now signs `TarlProof` certificates
  with Ed25519, and `ProofVerifier.add_ed25519_key()` verifies them with only
  the public key. Legacy HMAC-SHA256 proof signing remains supported for
  compatibility, but docs now distinguish symmetric MACs from non-repudiable
  signatures.
- `tarl verify` accepts `--ed25519-key ID:HEX_PUBLIC_KEY` for CLI verification
  of Ed25519-signed proof JSON.

### Fixed — Governed stdout bypass

- The callable `print(...)` builtin now routes through the same governed-mode
  `write/stdout` capability gate as the `pour` statement. In governed mode it
  fails closed without policy authority and records a `TarlProof`; with an
  attached policy that ALLOWs `action == "write"`, it executes normally.
- Imported stdlib modules now wrap sensitive callables with capability checks
  after import. Allowing `action == "import"` no longer implicitly grants
  filesystem writes, network calls, process execution, environment mutation,
  logging output, test output, or SQLite operations. The capability/action
  table is centralized in `module_system.SENSITIVE_STDLIB_CAPABILITIES` so every
  sensitive callable carries an explicit `read`/`write`/`network`/`execute`
  action.

### Fixed — Imported `.thirsty` modules ran ungoverned (C035)

- Importing a `.thirsty` source file from a governed module now executes it
  under the **caller's** governed runtime (policy engine + authority), instead
  of a detached core-mode interpreter. An imported module's top-level effects
  are gated during import, and the function closures it exports are gated when
  later called from governed code. A denial during import surfaces as a
  `GovernanceViolation` and is not swallowed into `spillage`.

### Fixed — Governed parse errors no longer smuggle statements (C036)

- A `governed` module with any parse error now fails closed: the parser
  discards all recovered statements and the interpreter refuses to run the
  program, raising a `GovernanceViolation` with a DENY proof. Non-governed
  modules keep error recovery. (Member access after `.` also now accepts
  keyword-like member names such as `log.error`.)

### Added — Strict, opt-in proof verification (C025)

- `ProofVerifier(require_signature=…, allowed_signature_algorithms=…,
  require_policy_source=…)` can reject unsigned proofs, restrict the accepted
  signature family (e.g. Ed25519-only, rejecting HMAC), and require a policy
  source for hash binding. Defaults are unchanged (permissive). `tarl verify`
  gains `--require-signature` and `--ed25519-only`.

### Added — Governed build artifacts must declare governance loss (C034)

- `thirsty build` refuses to emit a governance-dropping target (`js`, `llvm-*`,
  `wasm-pyodide`) for a `governed` module by default. `--allow-governance-loss`
  is required to proceed; it warns on stderr and records
  `build.governance_loss = true` in the emitted manifest.

### Fixed — `->` pipeline operator crashed at runtime

- `Interpreter._evaluate_pipeline` walked a non-existent `.steps` attribute on
  the binary `PipelineExpr` node (which has `left`/`right`), so any `->`
  expression raised `AttributeError`. It now feeds the left value into the right
  operand (same semantics as the `|` pipe). Added a regression test.

### Changed — Type hygiene and PEP 561

- The package now ships a `py.typed` marker and is clean under `mypy`. The
  canonical, flag-free invocation is `mypy -p utf` (configured via `mypy_path`
  + `explicit_package_bases` in `[tool.mypy]`, with a `z3.*` override for the
  optional, stub-less `analysis` extra): **0 errors across 42 modules**.
- Fixes include: removing the `_z3 = None`/`import z3` type-confusion in
  `analyzer.py` and `convergence.py`; replacing `callable` used as a type
  annotation with `Callable[..., Any]`; eliminating implicit-`Optional`
  defaults; giving the parser's expression methods proper AST return types;
  annotating containers (`_VERDICT_RANK`, `TYPE_NAME_MAP`, token lists, scope
  walkers); and coercing `Any`-typed returns (`json.loads`, sqlite rows) at
  trust boundaries. Behavior is unchanged.

### Fixed — Z3 analysis heap corruption under concurrency

- The LSP runs coverage/shadow analysis in a daemon thread while the main
  thread also drives z3, whose Python bindings share a single, non-thread-safe
  global context. Cyclic GC could call `Z3_dec_ref` from a thread other than
  the one using the solver, corrupting the z3 heap (a Windows `0xC0000374` /
  access-violation crash in `Z3_model_dec_ref`). `PolicyAnalyzer` now serializes
  every z3 entry point through a process-wide lock and collects z3 garbage
  inside that lock, so all z3 reference-counting happens on one thread.

---

## [0.5.0] - 2026-06-24

### Added — Build backends, file imports, LSP, and language features

- **Build backends:** `thirsty build --target llvm-ir` emits textual LLVM IR;
  `llvm-asm`/`llvm-obj`/`llvm-exe`/`llvm-jit` drive `llc`/`clang`/`lli` when a
  toolchain is present (clear error otherwise). `--target wasm-pyodide` emits a
  Pyodide (Python-in-WebAssembly) HTML bundle that runs the program in-browser.
- **File imports:** `import "path/to/x.thirsty"` now loads, parses, interprets,
  and exposes a module's top-level functions and values.
- **Language server:** `thirsty lsp --stdio` and `thirsty lsp --port N` run a
  real JSON-RPC language server (syntax diagnostics, hover, go-to-definition).
- **Language features:** `let` (immutable binding), the `for … in` keyword loop,
  `:=` (define-and-assign a new mutable binding), and the `strict` (every
  binding must be initialized) and `pure` (no I/O) module modes.

### Fixed — Cross-platform and correctness bugs

- `thirst::collections.zip` recursed infinitely (shadowed the builtin) — fixed.
- The formatter crashed on `pour` statements (`PourStmt.target`) — fixed.
- Windows `UnicodeEncodeError` (cp1252) writing the shadow-thirst mermaid graph
  and the `thirsty docs` HTML — both now write UTF-8.

### Changed — Quality gate

- Test suite expanded to ~995 tests; coverage raised to **90%+** and the CI
  coverage floor lifted from 55% to **90%**. Removed several unreachable dead
  branches surfaced by the coverage work.

### Fixed — Operator precedence (breaking semantic correction)

- **Critical:** the expression parser's precedence table was dead code.
  `_get_precedence()` was read *after* the operator was consumed, so it saw the
  right operand (precedence 0) and every binary operator collapsed to one
  right-associative level (`2 * 3 + 4` → 14; `10 - 2 - 3` → 11). Predicates in
  `requires`/`ensures`/`invariant` therefore did not mean what was written, so
  deny-by-default guards failed **open** (`balance - amount >= 0` parsed as
  `balance - (amount >= 0)`). The operator's precedence is now captured before
  advancing; arithmetic, comparison, and logic bind correctly and
  left-associatively. Unary `-` binds tighter than `*`; logical `not` binds
  looser than comparison. This changes the value of any program that relied on
  the old (incorrect) parse. Locked in by `tests/test_parser_precedence.py`.

### Changed — Governance fails closed

- **High:** the capability gate no longer fails open. In `governed` mode a gated
  capability (`pour`/`sip`/import) is now **denied with a proof** unless a TARL
  policy engine + authority are wired and return ALLOW. Previously, governed
  mode without a policy ran ungated — governed mode implied authority. Core
  (ungoverned) mode is unaffected. Locked in by `tests/test_gate_fail_closed.py`.
- **Medium:** every governed boundary decision now carries a proof. Contract
  (`requires`/`ensures`/`invariant`) ALLOW and DENY emit a `TarlProof`
  certificate (predicate trace, verdict), not just policy-engine decisions.

### Fixed — Documentation truth

- **Medium:** corrected "signed `TarlProof`" overclaims (README,
  `docs/governance_model.md`, `spec.py`, `runtime.py`). Proofs are **unsigned by
  default**; signing is opt-in HMAC-SHA256 — a *symmetric* MAC, forgeable by any
  key holder, **not** a non-repudiable signature. No Ed25519 path is implemented.
- **Low:** removed dead diagnostics **E051** (never raised) and **E052**
  (unreachable — the parser only builds a `GovernedFunctionDecl` when a contract
  clause exists).

---

## [0.4.0] - 2026-06-22

This release makes the governance stack durable: the language runs its own
surface, governance is maximal, the semantic verifiers reason (and prove)
rather than grep, and CI is the gate.

### Added — Maximal governance

- `ensures` postconditions (`result` bound after the body) and `invariant`
  predicates checked at both call entry and exit, on functions **and** methods
  (design-by-contract, valid in any mode).
- Capability gates: in governed mode, module imports and I/O (`pour`/`sip`) are
  routed through the attached `TarlRuntime` (`evaluate_with_proof`), deny-by-
  default, with a `TarlProof` on denial (unsigned by default; see the
  Unreleased note correcting the earlier "signed" wording). Time-windowed
  policies govern a call through the same path.
- Checker: function/class **hoisting** (forward references and mutual recursion
  now resolve), static **E053** for a governed call from `core` mode.

### Added — Layered semantic verifiers

- **Convergence** (Shadow Thirst) is now three layers: alpha-renamed structural
  AST equality (a sufficient fast proof), **Z3** symbolic equivalence over the
  integer-arithmetic subset (`thirsty-lang[analysis]`; each query in an isolated
  `z3.Context`, hardened to fall back on any native failure), and
  **execute-and-compare** over seeded inputs that reports the diverging input as
  a counterexample. Equal-but-differently-shaped blocks now promote; subtly
  different ones reject with a witness. The sampling layer abstains on blocks
  with observable effects.
- **Determinism** is a taint dataflow (`EffectAnalysis`): non-determinism is
  followed through aliases to a fixpoint, closing the "alias `now` into a
  variable and call it" evasion.
- **Thirst of Gods** links each `cascade` to an enclosing `spillage` handler by
  lexical containment, so "every cascade has an error-aware consumer" is
  literally enforced rather than mere co-presence.

### Added — Correctness floor

- Real array/reservoir literals, working `flood`/`evaporate`/`new`, variable
  reassignment, OOP member access + method dispatch, `cascade` await, and
  `spillage` no longer swallowing `return`. UTF-8-safe CLI output on Windows.
- Every shipped example parses, type-checks, and runs in CI
  (`tests/test_examples.py`).

### Added — Stability

- CI now runs `ruff`, the full suite on 3.11/3.12 with a 55% coverage floor, and
  executes every example through its CLI; a wheel-build/import smoke job remains.
- Cleared the full ruff lint debt (883 → 0) under the project config; replaced
  `import *` with explicit imports across the core language modules.
- New `docs/STATUS.md` feature matrix maps every capability to a test; grammar
  docs reconciled to the implemented surface.

### Fixed

- `_evaluate_new`, `_evaluate_flood`, `_evaporate` read AST fields the nodes did
  not have; reassignment was a silent no-op; member access was unimplemented.

---

## [0.3.0] - 2026-06-22

### Added — Real runtime governance enforcement (Thirsty-Lang)

- New `requires` keyword: `glass f(x) requires <expr> { ... }` declares a
  **governed function** with a precondition (parser now emits
  `GovernedFunctionDecl` with the parsed `requires_expr`)
- Interpreter enforces governance on every governed call (`_enforce_governance`),
  layered and deny-by-default: (1) the `requires` precondition is evaluated and
  must be truthy; (2) calling a governed function outside `governed` mode is
  denied (runtime counterpart of `E053`); (3) when a `TarlRuntime` is attached
  via `Interpreter.attach_tarl(...)`, the call is routed through the policy
  engine and a non-`ALLOW` verdict denies, recording a signed `TarlProof`
- New `GovernanceViolation` exception; it is a hard floor — `spillage` handlers
  cannot catch it
- CLI `thirsty run` gains `--policy <file.tarl>` (routes governed calls through a
  policy); `--authority <tag>` now injects the authority tag into the governance
  context. Denials print `governance denied: …` and exit non-zero

### Changed — Shadow Thirst analyzers now reason over the AST

- All six analyzers parse `shadow`/`invariant`/`canonical` blocks with the real
  Thirsty-Lang lexer + parser and walk the resulting AST instead of scanning
  substrings (with a lexical fallback when a block does not parse). Determinism
  matches non-deterministic *calls* (not like-named variables), Plane Isolation
  detects real writes into `canonical_*` bindings (not the word in a comment),
  and Canonical Convergence uses structural AST equivalence (alpha-renamed shape
  and return arity)

### Changed — Thirst of Gods detection is now structural

- `to_gods()` walks the whole AST and decides the deity contract from real
  constructs (`CascadeCall`, `SpillageStmt` with handlers, `CleanupStmt`,
  `ClassDecl` with `init`) found anywhere in the tree, rather than matching
  functions by name

---

## [0.2.0] - 2026-06-20

### Added — Phase 1: Condition Algebra

- Replaced regex tokenizer with a proper state-machine lexer in `core.py`
- Historical 0.2.0 behavior: nested attribute access walked dictionaries and a
  missing key returned `false`. **Superseded and security-fixed in 0.8.6:**
  missing, malformed, and conflicting paths are distinct fail-closed states and
  never become boolean false.
- Full arithmetic operators: `-`, `*`, `/`, `%` alongside existing `+`
- Set membership: `value IN [...]` and `value NOT IN [...]` as first-class operators
- Dynamic source binding: `source:name` references a live data provider registered via `TarlRuntime.register_source(name, callable)`; missing source evaluates to `[]` (never silently ALLOWs)
- Temporal builtins injected at evaluation time: `CURRENT_HOUR`, `CURRENT_DAY`, `CURRENT_WEEKDAY`, `CURRENT_MONTH`, `CURRENT_YEAR`, `CURRENT_TIMESTAMP`
- String predicates: `MATCHES(field, regex)`, `STARTS_WITH`, `ENDS_WITH`, `CONTAINS` — safe, no eval, no import
- Utility functions: `LEN`, `LOWER`, `UPPER`, `ELAPSED_SINCE(iso_timestamp)`
- Universal/existential quantifiers: `ALL(collection, v -> condition)`, `ANY(collection, v -> condition)` over context list values

### Added — Phase 2: Policy Composition

- `EXTENDS` operator: child rules evaluated first; falls through to parent on no match; `STOP` keyword blocks parent fallthrough
- `RESTRICTS` operator: child and parent evaluated independently; final verdict = `meet(child, parent)` — stricter wins
- `INCLUDE "file.tarl" AS alias` and `INCLUDE policy_name AS alias`: pre-evaluate sub-policies, inject verdicts as context variables
- `policy_set` blocks with `combine UNION|INTERSECT|MAJORITY [...]` group operators
- New `composer.py`: `PolicyComposer` registry/evaluator for composed policies; `CompositionError` for unknown parents and circular references
- Cycle detection via `chain: FrozenSet[str]` — catches `A EXTENDS B EXTENDS A` at evaluation time

### Added — Phase 3: Static Analysis Engine

- New `analyzer.py`: `PolicyAnalyzer` backed by Z3 SMT solver (optional dep: `pip install thirsty-lang[analysis]`)
- **Coverage analysis** (`tarl analyze coverage`): finds context regions that fall through to DEFAULT_DENY
- **Dead rule detection** (`tarl analyze shadows`): identifies rules that can never match because an earlier rule always fires first
- **Conflict detection** (`tarl analyze conflicts`): finds pairs of rules with overlapping conditions and different verdicts
- **Policy equivalence** (`tarl analyze equiv policy_a.tarl policy_b.tarl`): proves two policies produce identical verdicts for all contexts
- **Refinement check** (`tarl analyze refines strict.tarl permissive.tarl`): proves every context the strict policy allows is also allowed by the permissive policy
- `tarl analyze` CLI command; graceful degradation when Z3 is absent

### Added — Phase 4: Proof-Carrying Evaluation

- `TarlProof` dataclass: `Π = (H(P), H(c), k, v, T, σ)` — SHA-256 policy hash, SHA-256 context hash, matched rule index, verdict, evaluation trace, HMAC-SHA256 signature
- `TarlRuntime.evaluate_with_proof()`: returns `(TarlDecision, TarlProof)` with full per-rule trace
- HMAC-SHA256 signing via `TarlRuntime.set_signing_key(key_id, secret_bytes)`; unsigned proofs are valid (signature field is empty string, not absent)
- New `verifier.py`: `ProofVerifier` and `VerificationResult` for independent verification without the runtime
- `tarl verify proof.json [--policy policy.tarl] [--hmac-key id:hex]` CLI command; exits 0 on valid, 1 on tampered/invalid
- Proof canonical bytes are deterministic (JSON, sorted keys) — verifiable by any implementation

### Added — Phase 5: Temporal Governance

- Time-bound verdicts: `when condition => ALLOW for: 4h` — `TarlDecision.expires_at` stamped at evaluation time
- `TarlDecision.is_expired()`: caller re-check hook; engine stamps `expires_at` but never auto-re-evaluates
- Policy effective windows: `valid_from`, `valid_until`, `on_expiry` directives on policy blocks
- Policy succession: `if_unresolved_after: 8h => revert_to: baseline_access` — emergency policies with built-in sunset clauses
- Succession cycle detection in `PolicyComposer._evaluate_policy()` — cycles raise `CompositionError`, not `RecursionError`
- `TarlAuditArchive`: append-only SQLite-backed proof store; thread-safe via `threading.Lock`; `check_same_thread=False`
- `TarlAuditArchive.query(verifier=)`: optional `ProofVerifier` filters proofs with cryptographically invalid signatures; unsigned proofs pass through; without a verifier, rows are returned with no tamper check
- `TarlRuntime.set_archive(archive)`: proofs from `evaluate_with_proof()` stored automatically
- Temporal policies bypass the LRU cache so window checks and `expires_at` timestamps are never stale
- `tarl audit query [--db] [--verdict] [--from] [--to] [--limit] [--json]` CLI command
- New `archive.py`

### Added — Phase 6: Governance IDE Surface

- `TarlExplainer`: walks every rule in policy order, records `RuleTrace` (matched / not-matched / skipped-after-first-hit), surfaces temporal exits, stamps `expires_at`; `PolicyExplanation.format(verbose=)` and `.to_dict()`
- `tarl explain <policy.tarl> [--context JSON] [--verbose] [--json]` CLI command
- `TarlTestRunner`: parses and runs `.tarl_test` test suites; `run_file()`, `run_directory()` (recursive), `run_text()`
- `.tarl_test` file format: `policy_file:` or inline `policy:` block, `test "name":` cases with `context:` (JSON), `expect: ALLOW|DENY|ESCALATE`, optional `expect_rule: <int>`; malformed files surface as `load_error`, never crash the run
- `tarl test <path-or-dir> [--json]` CLI command; exits 1 on any failure
- `TarlLanguageServer` (LSP, JSON-RPC over stdio): full text-document sync, syntax diagnostics (synchronous, published immediately), Z3 dead-rule warnings and coverage-gap hints (async daemon thread with version-guard to discard stale results), thread-safe stdout writes via `_write_lock`
- LSP hover: markdown card for rule lines (verdict, condition, time-bound duration) and policy headers (composition, effective window)
- LSP definition: resolves `EXTENDS`/`RESTRICTS` parent to same-document location; resolves `INCLUDE "file.tarl"` to file URI
- `tarl-lsp` console script entry point
- New `explainer.py`, `tester.py`, `lsp.py`

### Added — Runtime Observability

- `TarlRuntime.throw_stats() -> dict`: per-rule exception frequency counter, symmetric to `_hit_counts`
- `_evaluate_rule()` now returns `(matched, decision, threw: bool)`; `_throw_counts` incremented in both `evaluate()` and `evaluate_with_proof()`
- `set_policy()` resets `_throw_counts` alongside `_hit_counts`
- Dead-by-exception predicate: `throw_count > 0 and hit_count == 0`; partial-throw state: both nonzero
- Counter reflects distinct cache-missing contexts that threw, not call frequency; documented in `throw_stats()` docstring

### Fixed

- `TarlRuntime.evaluate()`: result selection now iterates in policy order (`range(len(policy.rules))`) rather than hit-count order, preserving first-match-wins semantics under adaptive ordering — a rule with more historical hits could previously displace an earlier rule that also matched
- `PolicyComposer`: succession cycle detection (`revert_to: A → B → A`) now raises `CompositionError` using the same `chain: FrozenSet[str]` mechanism as `EXTENDS`/`RESTRICTS`; previously would hit Python's recursion limit
- `TarlAuditArchive.query()`: added `verifier=` parameter; without it, rows were returned from SQLite with no tamper check despite the archive being positioned as tamper-evident storage

---

## [0.1.5] - 2026-06-19

### Fixed
- TarlRuntime.evaluate(): preserve first-match-wins semantics by collecting futures in submission order (not completion order)
- utf.tarl public API: export TarlVerdict, TarlDecision, TarlPolicy, TarlRule, DEFAULT_DENY, TarlRuntime from __init__.py
- tests/test_tarl.py: sys.path now points to src/ (not repo root) to avoid ModuleNotFoundError

---

## [0.1.4] - 2025-06-19

### Added
- T.A.R.L. (Thirsty's Active Resistance Language) implementation:
  - Policy parser and sandboxed expression evaluator
  - LRU-cached runtime with parallel rule evaluation
  - Default-deny governance model for security
- CLI support for TARL policy evaluation (tarl eval, tarl parse)
- Lockfile-aware module resolution (--locked flag)
- Reserved Tier 5/6 security keywords documented in GRAMMAR.md
- Smoke test workflow (CI): validates all CLI entry points and imports on Python 3.11, 3.12
- 6 console script entry points: thirsty, thirst-of-gods, tarl, tscg, tscg-b, shadow-thirst
- Optional dev dependencies: pytest, black, ruff, mypy
- Pre-commit hooks: version sync, pyproject validation, entry point checks
- GPG signing guide for wheel releases (docs/SIGNING.md)
- CI enhancement: setuptools version pinning in release workflow
- CI enhancement: wheel contents verification step
- Comprehensive governance model documentation (docs/governance_model.md)

### Changed
- Package structure: added thirsty_lang shim package for import parity
- Enhanced .gitignore with test/coverage/type-checking artifacts

### Fixed
- Govern --auto-tarl TarlRuntime evaluation (indentation + body_len)
- TarlRuntime.body_len now uses BlockStmt.stmts correctly
- Double-print bug in drink/pour operations (now return None)
- LICENSE copyright year: updated to 2025-2026 range
- Console scripts: added tscg, tscg-b, tarl, shadow-thirst to entry points
- CLI: tscg-b now accepts --help/-h flags

---

## [0.1.3] - 2025-06-12

### Added
- README enhancements: install section with pinned/upgrade instructions
- Version reference bumped to 0.1.3 throughout

### Fixed
- Double-print issue resolved (drink/pour functions)

---

## [0.1.2] - 2025-06-10

### Added
- Dynamic __version__ via importlib.metadata
- Fallback version handling for editable installs

### Fixed
- Import path compatibility: from src.utf → from utf for PyPI packages

---

## [0.1.1] - 2025-06-08

### Added
- thirsty_lang shim package for backward compatibility
- __version__ dynamic synchronization

### Fixed
- __version__ sync between utf.thirsty_lang and CLI output

---

## [0.1.0] - 2025-06-01

### Added
- Initial release of Thirsty-Lang
- Tier 1 (Core) language implementation
- 11 CLI subcommands (run, repl, fmt, new, build, govern, add, audit, lock, doctor, lsp, docs)
- Standard library with 14 namespaces
- Type system with generics and type inference
- Module system with import resolution
- Package manager integration
- Security framework (sanitization, armor, security blocks)
- Mutation analysis and shadow execution
- Comprehensive documentation

### Features
- Governance-first design philosophy
- Deny-by-default policy model (T.A.R.L.)
- Historical 0.1.0 claim: no runtime dependencies. Current releases require
  `cryptography>=41.0` for proof and authority surfaces.
- Apache 2.0 license

---

## Historical Roadmap (superseded)

The following early-version plan is retained only as release history. It is not
the current roadmap; several items shipped, changed direction, or were replaced
by the 0.8.x governance and release model.

### Planned for 0.1.6+
- Pre-commit hook integration for contributor workflow (expanded)
- GPG-signed wheel releases
- Extended type checking (mypy integration)
- Code coverage tracking
- Automated changelog generation

### Planned for 0.2.0+
- Tier 2 language enhancements (task scheduling, network policies)
- Tier 3-6 language tiers
- External system integration (HTTP, SQL, etc.)
- Advanced governance models
- Performance optimizations
- IDE plugin support (VSCode, JetBrains)

---

## Legend

- **Added** — New features or functionality
- **Changed** — Changes to existing functionality
- **Fixed** — Bug fixes
- **Removed** — Deprecated or removed features
- **Security** — Security-related updates or advisories

---

For upgrade instructions, see [CONTRIBUTING.md](CONTRIBUTING.md).
For installation, see [README.md](README.md).
