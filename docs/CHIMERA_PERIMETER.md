# Chimera perimeter and BubbleGum

`thirsty perimeter` opens one local, read-only catalog session over standard input and output. Applications can also embed `utf.thirsty_lang.chimera.ChimeraSession`, or use the [optional WebSocket endpoint](../governance/README.md). Ordinary program execution continues to use the language's existing TARL and shield paths. This perimeter protects the catalog operations routed through its session.

## Try the diversion

Run `thirsty perimeter` and enter one JSON object per line:

```jsonl
{"action":"read","target":"release"}
{"action":"read","target":"archive"}
{"action":"list","target":"catalog"}
{"action":"read","target":"reference"}
{"action":"export","target":"archive"}
```

The first read returns the installed language version. The public reference is the shipped data-report program. The second read touches a reserved canary and moves this session into a synthetic catalog. Replies continue to use the catalog's ordinary response fields. Subsequent requests cannot invoke the public reader, even when a policy would normally allow them. Another connection has its own state.

In the synthetic catalog, two distinct observations arm the reveal: listing the catalog and reading its reference. Once both have happened, an archive export returns `{"status":"closed","message":"BUBBLEGUM"}` and ends the stream. Repeating an observation cannot substitute for the other one. These steps measure interaction with synthetic resources; they make no inference about a person's intentions. The responses can be compared across sessions, so diversion does not guarantee indistinguishability.

## Host contract

- The host selects the policy. Pass `--policy catalog.tarl` to use a TARL policy file. The default policy allows catalog reads and lists. The only real resources are `release` and `reference`. No catalog operation executes a command or exports an archive.
- An embedding host creates a session with its existing `CapabilityBroker`, optionally providing a stricter `classify(action, target)` or a trusted `read_resource(target)` for the two catalog entries. Every real access requires broker approval. A denial or the canary selects diversion; an escalation without a denial returns `{"status":"review"}`. A catalog reply cannot serve as authorization for an external effect.
- The host owns the session object and its lifecycle. Requests are serial; concurrent use of a single object is refused. A fresh connection or process starts a fresh session, so an outer application remains responsible for principal authentication and cross-connection controls.
- After the reveal the embedding host can inspect `session.reveal`, an immutable record containing the diversion cause and a count of synthetic requests saturated at 65,535. The record contains no raw prompts or identity. Retaining records beyond a session requires the host to store them.
- Frames contain exactly `action` and `target` and are limited to 2,048 UTF-8 bytes. The CLI reports a malformed frame and continues, or terminates on an oversized line. The WebSocket closes on a malformed frame.

## Project-AI lineage

This local adaptation follows Project-AI's Chimera perimeter (classify traffic and serve decoys locally), holographic layer manager (quietly divert a single participant), and Bubblegum protocol (reveal after activity in the decoy environment). Here the protected surface is a TARL-mediated language catalog. The decision to reveal is deterministic, with bounded state and no outbound proxy, real command execution, or credential collection.

[Original per-user diversion](https://github.com/IAmSoThirsty/Project-AI/blob/7650aa14dd8e3832e9dfd4d438000dd4e1f273d8/kernel/holographic.py#L332) · [Original Bubblegum protocol](https://github.com/IAmSoThirsty/Project-AI/blob/7650aa14dd8e3832e9dfd4d438000dd4e1f273d8/kernel/deception.py#L52)
