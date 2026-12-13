# 0068. Connector Operation Progress

## Status

Proposed on 2026-12-13 for review by the maintainers of ms-markets and its consumers.
This proposal adds documentation and examples only. It reserves no live routes.

## Context

An account sync can finish in its HTTP request, asset registration can return a handle
before work starts, and a portfolio run can finish in a separate process. The application
that shows progress needs to know what happened even when the response was lost. A new
replica must be able to answer the same question.

[ADR 0041](0041-installable-provider-http-toolkit.md) puts shared HTTP types in
`msm.api.http`. Its `ObservableOperation` already defines ordered steps, errors, lifecycle
times, an operation identifier and a polling delay. It also carries the action's request
and result. These can contain account data. Some clients validate those models strictly.
Changing them in place would break existing clients and expose more than a progress view needs.

## Decision proposed

### One contract and one owner for its definition

Publish **OperationProgress v1** in `msm.api.http` as a read-only projection of an
`ObservableOperation` or equivalent durable evidence of work. Reuse `OperationStep`
and `OperationError`. Keep the request, result and four-state status of the original
`ObservableOperation` intact. Only the progress view adds `uncertain`.

The [proposed JSON Schema](0068/operation-progress-v1.schema.json) is the normative wire
shape. The [shared conformance examples](0068/operation-progress-v1.examples.json) cover
accepted and rejected histories. This ADR defines behaviors that require more than one
snapshot to check. On implementation, ship the model, schema and examples together and
fail CI if they disagree. All connectors import the same released type. Clients in other
languages consume its schema. A change to the closed field set or status vocabulary needs
a new schema version. New action and step keys use the same schema.
The projection narrows action, step and error keys to lower-case snake case. Normalize
legacy keys when projecting them. Use UTC timestamps ending in `Z`.

Each producer owns its authorization, execution, evidence and storage. The Markets API
hosts no shared progress table. Consumers never query a different producer's tables.
This preserves [ADR 0047](0047-markets-api-application-boundary.md) and
[ADR 0060](0060-producers-publish-markets-reads-only-its-own-tables.md).

### How to start and observe an attempt

1. Advertise support per action in its OpenAPI operation with
   `x-operation-progress: {schema_version: 1, events: false}`. Enable a caller only after
   its deployed route supports that version. A missing declaration means legacy behavior.
   Gateways may disable events independently. No write is a capability probe.
2. On supported actions a caller may add `?operation_uid={uuid}`, a fresh lowercase
   UUID v4 per logical attempt. It can start observing before a slow POST returns.
   Authenticate and authorize first. A producer can also allocate the key for an accepted
   job and return it through an agreed response header, `Operation-Uid`. If both are
   present they must agree. Keep the existing action's status, body and business identifiers.
   A legacy JobRun UID or domain operation UID can be mapped privately to this key.
3. **Required** — `GET /v1/operations/{operation_uid}/progress` returns the latest JSON
   snapshot, HTTP 200 and `Cache-Control: no-store`. Keep existing result endpoints such
   as `GET /v1/operations/{operation_uid}` and job-run lookups unchanged. Progress reads do
   no work beyond authentication, authorization and reading recorded state.
4. **Optional** — `GET /v1/operations/{operation_uid}/events?after={version}` serves
   `text/event-stream` with the same access and cache rules. An SSE frame has event type
   `progress`, the decimal snapshot version as its ID and the entire JSON snapshot as data.
   On connection, send the latest snapshot if newer than the cursor. An absent cursor means
   zero. Intermediate versions may be skipped. Close on a stopped state. On a stale or
   ambiguous cursor, recover with the JSON read. Heartbeats never advance the version.
   An observer disconnect only ends observation. Recheck permissions during streaming.
   Use a nonnegative integer for `after`. The client sends its last accepted version,
   including on reconnect. For the example below, send `id: 2`, `event: progress`,
   then `data: ` followed by the compact JSON object and a blank line.

The query key correlates work. It carries no authority. Bind it to the verified caller,
effective owner, action, resource and validated input fingerprint in the correct environment.
Use a domain-specific safe fingerprint. Never retain credentials or a reusable request body.
A different owner gets the same 404 as an unknown key. The same owner reusing a key for
different work gets 409. An atomic claim guards dispatch even when two requests race.
A matching duplicate must never start another effect. The producer may return an already
known result or a conflict and let the caller observe the original attempt. Maintain a
separate resource guard when a second key could repeat an unresolved write.

### Reading a snapshot

```json
{
  "schema_version": 1,
  "operation_uid": "efb58354-a9b2-4c65-8021-96812b7cf2a1",
  "version": 2,
  "action": "account_sync",
  "status": "running",
  "current_step": "capture_holdings",
  "steps": [
    {
      "key": "capture_holdings",
      "label": "Update holdings",
      "status": "running",
      "message": null,
      "started_at": "2026-12-13T10:00:01Z",
      "completed_at": null
    }
  ],
  "message": "Updating your holdings.",
  "error": null,
  "created_at": "2026-12-13T10:00:00Z",
  "started_at": "2026-12-13T10:00:01Z",
  "updated_at": "2026-12-13T10:00:01Z",
  "completed_at": null,
  "poll_after_ms": 2000
}
```

`schema_version` selects this contract. `version` starts at 1 per attempt and increases
atomically on a committed change. Equal versions describe identical snapshots across all
replicas and transports. Ignore duplicates and older versions. Replace a snapshot as a
whole. Use UTC timestamps. Preserve creation time, set start time once work starts, and
keep the update time at or after the previous one. A terminal time records the confirmed
outcome. Set unavailable times to null.

| Status | Required evidence | Observation policy |
| --- | --- | --- |
| `queued` | Admitted, no executing step yet | Positive minimum delay |
| `running` | A real stage began, named by `current_step` | Positive minimum delay |
| `succeeded` | The promised domain result is committed | Stop, then read the normal result if needed |
| `failed` | Failure is established and any partial effects are known | Stop and show a safe error |
| `uncertain` | An effect may have happened and its result is unresolved | Stop automatic observation and writes, allow an explicit status check |

An observer may first see any state. Producers advance from queued to running or a known
outcome. Running can advance steps, finish or become uncertain. A lost acknowledgement at
dispatch can lead directly to uncertain. Only reconciliation using authoritative evidence
may move uncertain to succeeded or failed. Succeeded and failed are immutable. Reconciliation
is producer work outside the observation routes. An expired lease after possible dispatch
requires reconciliation. It never gives another worker permission to dispatch.

- Steps are ordered, with stable unique keys. Only `running` names a current step, and that
  key must name the single running step. Queued steps are pending or skipped. Group
  parallel work under one visible stage. Preserve completed history. An uncertain
  snapshot may retain the last observed running step as evidence. The overall status
  takes priority. A successful operation has only succeeded or skipped steps.
  A failed operation leaves no step marked running.
- Set `error` only for failed or uncertain. Reserve code `operation_uncertain` for the latter.
  All progress errors set `retryable` to false. Give messages and labels in the caller's
  product vocabulary. Omit raw inputs, credentials, personal identifiers, logs, internal
  URLs, platform handles, traces, exceptions and upstream text.
- Use positive `poll_after_ms` only for queued and running. Wait at least that long,
  back off on read failures and bound the observation period. Zero stops automatic
  reads. When a stream stalls or a page reopens, use a single JSON observer per attempt.
  A short race before admission may give 404. Limit that wait while the action is pending.
  A missing snapshot, timeout or lost stream never grants permission to repeat a mutation.
- Only a separate, explicit pre-effect startup refusal on the original request can allow
  the caller's existing safe retry policy. Refuse before consuming the claim, or persist
  proof of no dispatch and allow only an atomic re-entry. Keep the same key and input. A
  readiness wait is separate from the operation lifecycle. No status, poll delay or SSE
  event instructs a caller to resubmit.

### Common action vocabulary

| Action | Shared milestone or boundary |
| --- | --- |
| `account_sync` | `capture_holdings`, then `size_targets` and `allocate_funds` where supported |
| `account_registration` | Validate the account, persist registration, confirm required opening data |
| `account_delete` | Check dependencies, confirm retirement and removal where supported |
| `asset_registration` | `prepare`, `plan` or `execute`, `finalize` |
| `portfolio_create` | Validate inputs, create the definition, publish weights, commit the configuration |
| `portfolio_update` | Publish an observation and confirm the stored weights |
| `portfolio_run`, `bars_update` | Observe actual execution and the recorded result beyond submission |
| `executions_sync` | Confirm the requested reports were processed |
| `portfolio_build` | Application-level parent that also commits its own revision |

Report only supported actions and evidenced steps. A caller must render unfamiliar keys by
their safe label. A 202 submission alone cannot complete a run. A saved portfolio does
not prove a rebalance occurred. A composite action has its own key, sequence and success
condition. Keep the mapping to child keys private and translate the evidence once.

## Consequences

Shared storage, conditional writes and reconciliation cost more than an in-process progress
bar. They allow a different replica to serve a status read without repeating provider work.
Store the claim before an effect, record the result with the domain commit where possible,
and protect the gap between systems with reconciliation. Reject unsafe dispatch when the
claim cannot be persisted. Document retention per producer. Expiring a display snapshot
must preserve unresolved guards and the domain's replay protection.

Polling works on every supported route. Enable SSE only when the complete authenticated
path delivers small frames before the action completes. Keep the ordinary request deadline
independent. No connector must hold open a stream to another connector or to the browser.

## Validation and adoption

First publish an additive ms-markets release. Each connector then enables one action at a
time. Before advertising v1, run the common examples and these tests against that action.

1. Round-trip the schema, reject leaked fields and invalid transitions, and validate step
   references, timestamps and strictly increasing versions. Re-read unchanged snapshots.
2. Race two requests, restart a replica after dispatch, lose a reply after commit and
   reconcile a partial write. Verify no second effect and no success on admission alone.
3. Attempt another owner's status read and reconnect. Verify 404 and no side effects.
4. Demonstrate JSON-only recovery, bounded polling, optional event equivalence and legacy
   clients receiving their original results. No read may contact a broker or start a job.

## Related proposals

[Alpaca ADR 0035](https://github.com/mainsequence-projects/alpaca-connectors/blob/main/docs/adrs/0035_connector_operation_progress.md),
[Binance ADR 0024](https://github.com/mainsequence-projects/binance-connectors/blob/main/docs/adr/0024-connector-operation-progress.md) and
[Interactive Brokers ADR 0013](https://github.com/mainsequence-projects/InteractiveBrokersBackend/blob/main/docs/adr/0013-connector-operation-progress.md)
define what each connector can prove.
[HunchAPI ADR 0039](https://github.com/ms-private-projects/HunchAPI/blob/main/docs/adrs/0039-live-progress-for-long-running-requests.md)
uses the same schema for the parent operation. These links target the intended publication branches.
