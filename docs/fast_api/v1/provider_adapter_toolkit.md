# Provider adapter HTTP toolkit

`ms-markets` ships its provider-neutral FastAPI contracts and helpers in the
installable `msm.api.http` package. Connector repositories should import this
package instead of copying collection, discovery, bulk-preflight,
tabular-frame, operation, or structured-error models from the `apps/v1` source
tree.

## Public import boundary

```python
from msm.api.http import (
    InMemoryOperationStore,
    ResourceCollection,
    api_http_error,
    build_resource_discovery_spec,
    build_resource_collection,
    resource_column,
)
```

The package is part of the `msm` wheel. The project `apps/v1` FastAPI app
imports it directly; it has no re-export modules of its own.

## Collections and discovery

`ResourceCollection[T]`, `ResourcePageInfo`, and
`build_resource_collection(...)` implement
`command-center.resource_collection@v1`. The builder accepts an already
paginated row sequence and calculates exact page metadata. Invalid limits,
offsets, totals, or oversized pages fail instead of emitting an ambiguous
envelope.

`build_resource_discovery_spec(...)` builds strict
`command-center.resource_discovery@v1` metadata. Provider adapters supply only
their resource identity, columns, semantic filters, and authorized actions.
`resolve_resource_discovery(...)` rejects presentation query keys such as
`limit`, `offset`, and `ordering`, along with undeclared semantic keys.

## Tabular frames

`TabularFrameResponse` and `build_tabular_frame(...)` implement
`core.tabular_frame@v1`, the payload generic Command Center table, chart, and
transform consumers read. A route that returns a frame declares it with
`openapi_extra={"x-ui-contract": CORE_TABULAR_FRAME_CONTRACT}`; Adapter from API
discovery reads the contract from that declaration only.

The contract models omit unset optional fields instead of serializing them as
`null`, which the Command Center schemas reject, so a route does not need
`response_model_exclude_none`. `null` cell values in `rows` are kept. The
bulk-action and resource-collection models follow the same rule.

## Bulk actions and preflight

The public package contains the Command Center execution and preflight models,
safe relative-endpoint validation, explicit UUID selection normalization, and
the standard destructive-action descriptor. Provider services still own the
authorization checks, dependency inspection, and domain mutation itself.

## Structured errors

`api_http_error(...)` preserves already-formed `HTTPException` instances, maps
expected lookup and input failures to structured `404` and `400` responses,
and converts unexpected dependency failures to a sanitized retryable `503`.
It never includes the unexpected exception text in the public response.

Existing `apps/v1` routes that publish plain-text error details retain the
compatible `ErrorResponse` model. New provider adapters can use
`ApiErrorResponse` for machine-readable `{code, message, retryable}` details.

## Observable operations

`ObservableOperation[RequestT, ResultT]` defines the owner-pollable operation
wire shape, including steps, terminal errors, timestamps, and polling cadence.
`InMemoryOperationStore` supplies validated create, start, advance, succeed,
fail, and owner-scoped read transitions for local development and one-worker
applications.

The in-memory store is not restart-safe and must not be presented as durable.
A multi-worker or restart-safe provider deployment should persist the same
`ObservableOperation` model in a shared provider-owned repository while
preserving owner filtering on every read.

## Progress on a long request

An action that takes long but finishes in its own request can stream its progress on
its own response ([ADR 0068](../../ADR/0068-connector-operation-progress.md)). The
caller asks with `Accept: text/event-stream`. Without the header the action answers its
ordinary JSON.

```python
from fastapi import Request

from msm.api.http import (
    PROGRESS_STREAM_MEDIA_TYPE,
    OperationProgress,
    accepts_progress_stream,
    error_event,
    progress_event,
    progress_stream_response,
    result_event,
)


def stream(account_uid: str):
    try:
        for item in run_sync(account_uid):  # yields OperationProgress, then the result
            if isinstance(item, OperationProgress):
                yield progress_event(item)
            else:
                yield result_event(item)
    except Exception as exc:
        yield error_event(exc)


@app.post(
    "/v1/accounts/{account_uid}/actions/sync",
    responses={200: {"content": {PROGRESS_STREAM_MEDIA_TYPE: {}}}},
)
def sync(account_uid: str, request: Request):
    check_the_caller_and_the_account(account_uid)  # refusals stay ordinary HTTP errors
    if accepts_progress_stream(request.headers.get("accept")):
        return progress_stream_response(stream(account_uid))
    *_, result = run_sync(account_uid)
    return result
```

The stream carries zero or more `progress` events and then exactly one final event:

| Event | Data |
| --- | --- |
| `progress` | An `OperationProgress`: `action`, `current_step`, `steps`, `message`, `operation_uid`. Each one replaces the one before. |
| `result` | The body the action answers without the stream. |
| `error` | `{"status_code", "detail"}` of the HTTP error the action would have answered. `error_event` passes the exception through `api_http_error` first. |

`OperationProgress.from_operation(operation)` builds the snapshot from an
`ObservableOperation`, without its request and result, and sets `operation_uid`. A
caller that loses the stream can then read `GET /v1/operations/{operation_uid}`.

A caller reads the stream with `iter_progress_stream(response.iter_lines())`. It yields
the events, stops after the final one, and raises `ProgressStreamEndedEarly` when the
stream ends without one. That means the outcome is not known: it is not a failure and
not a reason to send the action again. `ProgressStreamParser` does the same one line at
a time, for an asynchronous client.

Progress is live only when every hop between the connector and the caller passes the
stream on as it is written. A hop that buffers the response delivers every event
together at the end.

## Account sync

Every venue connector captures an account's holdings into ms-markets as one
`AccountHoldingsSet`, and an application that holds accounts asks any
connector for that in the same way. The shared types are
`AccountSyncRequest`, `AccountSyncResult` and
`AccountSyncOperation = ObservableOperation[AccountSyncRequest, AccountSyncResult]`
with `action = "account_sync"`.

| `AccountSyncResult` field | |
| --- | --- |
| `account_uid` | Required. The synced `Account.uid`; it must match the request's. |
| `holdings_set_uid` | Required. The `AccountHoldingsSet` the sync published, or `null` when it published none. |
| `time_index` | Required. The snapshot's time, normalized to UTC. |
| `holdings_rows` | Required. How many holding rows the snapshot has. |
| `extra` | Optional object. Anything one venue adds, such as `unresolved_symbols`. Callers never depend on it. |

The convention:

- `POST /v1/accounts/{account_uid}/actions/sync` (`ACCOUNT_SYNC_PATH`) takes no
  body. `AccountSyncRequest.account_uid` records which account the operation
  syncs.
- The connector answers `200` with a terminal operation when it finishes the
  sync inside the request.
- It answers `202` with a `queued` operation when it queues the sync;
  `GET /v1/operations/{operation_uid}` (`OPERATION_PATH`) then returns the
  operation until it is terminal.
- A sync that ran and failed is `failed` with its `error`. A `succeeded`
  operation must carry its `AccountSyncResult`.
- A refused request, such as an unknown account or an account that is not the
  caller's, is an HTTP error in the shared error contract, not an operation.

A connector that queues syncs in one process can keep them in an
`InMemoryOperationStore[AccountSyncRequest, AccountSyncResult]`; the route
returns the stored operation as an `AccountSyncOperation`.

## Example

[`examples/msm/http_provider_contracts.py`](https://github.com/mainsequence-projects/MainSequenceMarkets/blob/main/examples/msm/http_provider_contracts.py)
constructs resource discovery metadata and a queued owner-scoped operation
without platform I/O.

## Verification

The public models are checked against the vendored Command Center SDK `0.1.13`
schemas and fixtures. Focused tests also cover discovery query rejection,
unexpected-error sanitization, operation transitions, owner isolation, and the
progress stream of a long request.
