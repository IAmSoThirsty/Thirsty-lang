# Triumvirate and Chimera

The repository-local FastAPI service evaluates a request with three text-pattern
checks. Galahad checks ethics terms, Cerberus checks security terms, and
CodexDeus checks constitutional terms. Any `DENY` takes precedence. With no
denial, an `ESCALATE` requires review. Only three `ALLOW` votes produce
`ALLOW`. The built-in matchers currently emit `ALLOW` or `DENY`.

| Route | Input | Returned decision | Audit behavior |
| --- | --- | --- | --- |
| `POST /chimera/verdict` | `prompt`, optional `context` | `verdict` and each pillar's verdict and reason | No entry |
| `POST /chimera/canary` | Same as verdict | `canary: true`, `would_be_verdict`, pillar verdicts, matched patterns and Four Laws diagnostics | No entry |
| `POST /intent` | `action`, optional `target`, `context`, `metadata` and `intent_id` | `verdict`, reason, pillar results and whether all three voted `ALLOW` | One in-memory entry accessible through `GET /audit` |

The route selects active or advisory evaluation. The canary reports what the
verdict route would decide for the same input. Its Four Laws diagnostics are
informational. For `/intent`, the declared action, target and metadata remain
authoritative. A conflicting key in the supplied context stays under
`context`. The request ID identifies the audit entry.

### Perimeter session

Connect to `ws://127.0.0.1:8001/chimera/perimeter` to use the optional
read-only catalog. Each connection gets its own sequential session and TARL
broker. Send JSON text messages containing exactly `action` and `target`.
For example, `{"action":"list","target":"catalog"}` lists the public entries
`release` and `reference`. Read an entry with
`{"action":"read","target":"reference"}`.

TARL gates catalog access and the three pillars can also refuse or hold a
request. An escalation returns `{"status":"review"}`. A denial or use of
the archive canary diverts the connection to an inert synthetic catalog.
Responses keep the normal catalog format. Listing the synthetic catalog,
reading its reference, and then requesting `export archive` reveals
`{"status":"closed","message":"BUBBLEGUM"}` and closes the connection. This
sequence produces a fixed message. It writes no archive. Disconnecting drops
all session state. A new connection starts at the public catalog.

The catalog accepts at most 2,048 UTF-8 bytes per message. Binary messages,
invalid JSON, duplicate keys and invalid request shapes close the connection.
For the matching transport limit, run from the repository root with this
checkout's editable language package, FastAPI, Uvicorn and its `websockets`
backend installed:

```sh
python -m uvicorn governance.triumvirate_server:app --host 127.0.0.1 --port 8001 --ws websockets --ws-max-size 2048
```

HTTP callers must enforce a returned decision before performing an effect.
The WebSocket exposes only the fixed local catalogs. It forwards no traffic
and writes no audit entry. Its host-supplied `catalog-reader` label supplies
no credential. Service authentication, transport logs, durable audit and OS
isolation belong to the embedding host. The Python wheel includes the shared
catalog engine and excludes this `governance/` server.
