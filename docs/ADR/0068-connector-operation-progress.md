# 0068. Progress Events On A Long Request

## Status

Accepted (2026-12-13) and implemented for 6.5.0 in `msm.api.http.progress_stream`.

This ADR was first proposed with a separate progress route read by a key. On 2026-12-13
the owner chose the shape below instead: the action's own response is the stream. The
first proposal is withdrawn and nothing of it was built.

## Context

Some requests take long but finish in their own HTTP call. An account sync that a
connector finishes inside the request is one. They are too short to be worth a job, and
long enough that the user who started them should see what is happening. Today the
caller sees nothing until the answer arrives.

Work that outlives its request is a different case and is already covered.
[ADR 0041](0041-installable-provider-http-toolkit.md) gives it `ObservableOperation`:
the action answers `202` with a queued operation, and the caller reads
`GET /v1/operations/{operation_uid}` until it is terminal. This ADR does not change that.

## Decision

### The action's own response is the stream

1. A caller that wants progress sends the action's own request with
   `Accept: text/event-stream`. Without that header the action answers exactly as it
   does today.
2. A connector that supports progress on that action answers `200` with
   `Content-Type: text/event-stream` and `Cache-Control: no-store`. A connector that
   does not support it answers its ordinary JSON. The caller tells the two apart by the
   response's content type. `*/*` never selects the stream.
3. A supported action lists `text/event-stream` beside `application/json` among its
   `200` responses in OpenAPI.
4. A request that is refused before the work starts is answered as the ordinary HTTP
   error in the shared error contract, not as a stream. This covers a caller that is
   not allowed, an unknown account and an invalid input. An action that queues its work
   answers its ordinary `202`.

There is no key, no second route and no stored progress. The stream is served by the
process that does the work.

### The events

A stream carries server-sent events of three types.

| Event | Data | How many |
| --- | --- | --- |
| `progress` | An `OperationProgress` | Zero or more |
| `result` | The body the action answers without the stream | Exactly one of the two, last |
| `error` | `{"status_code", "detail"}` of the HTTP error the action would have answered | Exactly one of the two, last |

Each event is one `event:` line and one `data:` line of compact JSON, then a blank line:

```text
event: progress
data: {"action":"account_sync","operation_uid":null,"current_step":"capture_holdings","steps":[{"key":"capture_holdings","label":"Update holdings","status":"running","message":null,"started_at":"2026-12-13T10:00:01Z","completed_at":null}],"message":"Updating your holdings."}

event: result
data: {"account_uid":"7d0c6d9e-5b1c-4a55-9b53-0d4b1a2f3c4d","holdings_rows":3}

```

- The `result` data is the same body the caller would get without the stream. A caller
  parses it with the model it already uses for that action.
- A failure after the stream started cannot change the HTTP status, which is already
  `200`. It is sent as the `error` event. Its `detail` is the `detail` of the error
  body, unchanged, and an unexpected failure is sanitized the same way as outside a
  stream.
- A line that starts with `:` is a comment. A connector may send one to keep the
  connection open. A caller ignores comments and event types it does not know.

### What a progress event says

`OperationProgress` has `action`, `current_step`, `steps`, `message` and `operation_uid`.
Its steps are `OperationStep`, the same model `ObservableOperation` uses.

- Every `progress` event carries the whole snapshot. A later one replaces the earlier
  one. The order of the stream is the order of events, so there is no version number.
- Step keys are unique. At most one step is running, and `current_step` names it.
  Between two steps `current_step` is null.
- A connector reports only the steps it really ran. Labels and messages use the
  caller's product vocabulary. They never carry credentials, raw inputs, personal
  identifiers, logs, traces or upstream text.
- `OperationProgress.from_operation(...)` builds the snapshot from an
  `ObservableOperation`, without its request and result.

### When the stream is lost

A stream that ends without a `result` or an `error` event tells the caller nothing about
the outcome. It is not a failure, and it is not a reason to send the action again.

`operation_uid` covers this for actions that record an operation. When a connector sets
it, the caller can read `GET /v1/operations/{operation_uid}` to learn how the action
ended. It is optional. An action that records no operation leaves it null.

### What ms-markets ships

`msm.api.http` gains:

- `OperationProgress`, `ProgressStreamError` and `PROGRESS_STREAM_MEDIA_TYPE`;
- for a connector: `accepts_progress_stream`, `progress_event`, `result_event`,
  `error_event` and `progress_stream_response`;
- for a caller: `iter_progress_stream` and `ProgressStreamParser`, which raise
  `ProgressStreamEndedEarly` when the stream ends without its final event.

The Markets API's own routes do not change.

## Consequences

The release is additive. An action that does not support the stream, and a caller that
does not ask for it, see no change.

A connector needs no storage for progress and serves it from any number of replicas,
because the stream stays on the connection that does the work.

Progress is live only when every hop between the connector and the caller passes the
stream on as it is written. This ADR does not verify that for any hosted path. A hop
that buffers the response delivers all the events together at the end: the answer is
still correct, only not live.

A dropped connection leaves the caller without the outcome unless the action records an
operation. That is the cost of having no key and no second route.

## Validation

`tests/msm/api/test_progress_stream.py` covers:

1. `OperationProgress` refuses repeated step keys, two running steps, a `current_step`
   that is not the running step, and fields outside the contract.
2. The projection from an `ObservableOperation` carries neither its request nor its
   result.
3. Only a caller that names `text/event-stream` gets the stream.
4. A FastAPI action answers JSON without the header and the stream with it, with the
   same result in both. A refusal before the work starts stays an ordinary HTTP error.
   A failure after the stream started ends it with a sanitized `error` event.
5. A caller's parser ignores comments and unknown events, stops at the final event, and
   raises when the stream ends without one.
