from __future__ import annotations

import datetime as dt
import json
import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError

from msm.api.http import (
    PROGRESS_STREAM_MEDIA_TYPE,
    AccountSyncOperation,
    AccountSyncRequest,
    AccountSyncResult,
    InMemoryOperationStore,
    OperationError,
    OperationProgress,
    OperationStep,
    ProgressStreamEndedEarly,
    ProgressStreamError,
    ProgressStreamParser,
    accepts_progress_stream,
    api_error,
    api_error_with_inputs,
    error_event,
    iter_progress_stream,
    not_found,
    progress_event,
    progress_stream_response,
    result_event,
)

SYNC_STEPS = [("capture_holdings", "Update holdings"), ("size_targets", "Size targets")]


def _step(key: str, status: str = "pending") -> OperationStep:
    return OperationStep(key=key, label=key.replace("_", " ").title(), status=status)


def _lines(*frames: str) -> list[str]:
    return "".join(frames).split("\n")


def test_progress_names_its_single_running_step() -> None:
    progress = OperationProgress(
        action="account_sync",
        current_step="capture_holdings",
        steps=[_step("capture_holdings", "running"), _step("size_targets")],
        message="Updating your holdings.",
    )

    assert progress.model_dump(mode="json") == {
        "action": "account_sync",
        "operation_uid": None,
        "current_step": "capture_holdings",
        "steps": [
            {
                "key": "capture_holdings",
                "label": "Capture Holdings",
                "status": "running",
                "message": None,
                "started_at": None,
                "completed_at": None,
            },
            {
                "key": "size_targets",
                "label": "Size Targets",
                "status": "pending",
                "message": None,
                "started_at": None,
                "completed_at": None,
            },
        ],
        "message": "Updating your holdings.",
    }


@pytest.mark.parametrize(
    ("current_step", "steps", "reason"),
    [
        ("a", [_step("a", "running"), _step("a")], "unique"),
        ("a", [_step("a", "running"), _step("b", "running")], "at most one running"),
        ("b", [_step("a", "running"), _step("b")], "name the running step"),
        (None, [_step("a", "running")], "name the running step"),
        ("a", [_step("a", "succeeded"), _step("b")], "only while a step is running"),
    ],
)
def test_progress_refuses_steps_that_contradict_current_step(
    current_step: str | None,
    steps: list[OperationStep],
    reason: str,
) -> None:
    with pytest.raises(ValidationError, match=reason):
        OperationProgress(action="account_sync", current_step=current_step, steps=steps)


def test_progress_refuses_fields_outside_the_contract() -> None:
    with pytest.raises(ValidationError, match="request"):
        OperationProgress.model_validate(
            {
                "action": "account_sync",
                "steps": [_step("a").model_dump()],
                "request": {"account_uid": str(uuid.uuid4())},
            }
        )
    with pytest.raises(ValidationError):
        OperationProgress(action="account_sync", steps=[])


def test_progress_between_two_steps_has_no_current_step() -> None:
    progress = OperationProgress(
        action="account_sync",
        steps=[_step("capture_holdings", "succeeded"), _step("size_targets")],
    )

    assert progress.current_step is None


def test_progress_is_projected_from_an_operation_without_request_or_result() -> None:
    store = InMemoryOperationStore[AccountSyncRequest, AccountSyncResult]()
    account_uid = str(uuid.uuid4())
    queued = store.create(
        action="account_sync",
        request=AccountSyncRequest(account_uid=account_uid),
        owner_uid="owner",
        steps=SYNC_STEPS,
    )

    assert OperationProgress.from_operation(queued).current_step is None

    running = store.start(queued.operation_uid, step_key="capture_holdings")
    progress = OperationProgress.from_operation(running, message="Updating your holdings.")

    assert progress.operation_uid == queued.operation_uid
    assert progress.current_step == "capture_holdings"
    assert [step.status for step in progress.steps] == ["running", "pending"]
    assert set(progress.model_dump()) == {
        "action",
        "operation_uid",
        "current_step",
        "steps",
        "message",
    }
    assert account_uid not in progress.model_dump_json()

    advanced = store.advance(queued.operation_uid, step_key="size_targets")
    assert OperationProgress.from_operation(advanced).current_step == "size_targets"

    failed = store.fail(
        queued.operation_uid,
        error=OperationError(code="sizing_failed", message="Targets could not be sized."),
    )
    after_failure = OperationProgress.from_operation(failed)
    assert failed.current_step == "size_targets"
    assert after_failure.current_step is None
    assert [step.status for step in after_failure.steps] == ["succeeded", "failed"]


@pytest.mark.parametrize(
    ("accept", "expected"),
    [
        ("text/event-stream", True),
        ("Text/Event-Stream", True),
        ("application/json, text/event-stream;q=0.9", True),
        ("text/event-stream; charset=utf-8", True),
        ("text/event-stream;q=0", False),
        ("text/event-stream;q=nope", False),
        ("application/json", False),
        ("*/*", False),
        ("text/*", False),
        ("", False),
        (None, False),
    ],
)
def test_the_stream_is_given_only_when_the_caller_names_it(
    accept: str | None,
    expected: bool,
) -> None:
    assert accepts_progress_stream(accept) is expected


def test_events_are_framed_as_one_event_one_compact_data_line() -> None:
    progress = OperationProgress(action="account_sync", steps=[_step("capture_holdings")])
    frame = progress_event(progress)

    event_line, data_line, *rest = frame.split("\n")
    assert event_line == "event: progress"
    assert data_line.startswith("data: {")
    assert rest == ["", ""]
    assert json.loads(data_line.removeprefix("data: ")) == progress.model_dump(mode="json")

    multiline = result_event({"note": "first line\nsecond line", "name": "Añadir"})
    assert multiline.count("\n") == 3
    assert "Añadir" in multiline


def test_the_result_event_carries_the_body_the_action_answers_without_the_stream() -> None:
    account_uid = str(uuid.uuid4())
    now = dt.datetime(2026, 12, 13, 10, 0, 3, tzinfo=dt.timezone.utc)
    operation = AccountSyncOperation(
        operation_uid=str(uuid.uuid4()),
        status="succeeded",
        current_step=None,
        steps=[_step("capture_holdings", "succeeded")],
        request=AccountSyncRequest(account_uid=account_uid),
        result=AccountSyncResult(
            account_uid=account_uid,
            holdings_set_uid=None,
            time_index=now,
            holdings_rows=0,
        ),
        created_at=now,
        updated_at=now,
        completed_at=now,
    )

    (event,) = iter_progress_stream(_lines(result_event(operation)))

    assert event.event == "result"
    assert event.is_final
    assert event.data == operation.model_dump(mode="json")
    assert AccountSyncOperation.model_validate(event.data) == operation


def test_the_error_event_carries_the_status_and_detail_of_the_http_error() -> None:
    (refused,) = iter_progress_stream(
        _lines(error_event(api_error(status_code=409, code="conflict", message="Already synced.")))
    )

    assert refused.event == "error"
    assert isinstance(refused.data, ProgressStreamError)
    assert refused.data.status_code == 409
    assert refused.data.detail == {
        "code": "conflict",
        "message": "Already synced.",
        "retryable": False,
    }

    (with_inputs,) = iter_progress_stream(
        _lines(
            error_event(
                api_error_with_inputs(
                    status_code=422,
                    code="invalid_inputs",
                    message="Some inputs are not valid.",
                    errors=[{"input": "symbol", "message": "Unknown symbol."}],
                )
            )
        )
    )
    assert with_inputs.data.detail["errors"] == [{"input": "symbol", "message": "Unknown symbol."}]


def test_the_error_event_sanitizes_an_unexpected_failure() -> None:
    (event,) = iter_progress_stream(
        _lines(error_event(RuntimeError("upstream said: token=secret-value")))
    )

    assert event.data.status_code == 503
    assert event.data.detail["code"] == "dependency_unavailable"
    assert event.data.detail["retryable"] is True
    assert "secret-value" not in event.data.model_dump_json()


def test_a_caller_reads_progress_then_stops_at_the_final_event() -> None:
    first = OperationProgress(
        action="account_sync",
        current_step="capture_holdings",
        steps=[_step("capture_holdings", "running"), _step("size_targets")],
    )
    second = OperationProgress(
        action="account_sync",
        current_step="size_targets",
        steps=[_step("capture_holdings", "succeeded"), _step("size_targets", "running")],
    )
    lines = _lines(
        ": keep-alive\n\n",
        progress_event(first),
        "event: something_newer\ndata: {}\n\n",
        progress_event(second),
        result_event({"holdings_rows": 3}),
        progress_event(first),
    )

    events = list(iter_progress_stream(lines))

    assert [event.event for event in events] == ["progress", "progress", "result"]
    assert events[0].data == first
    assert events[1].data == second
    assert events[2].data == {"holdings_rows": 3}


def test_a_stream_that_ends_without_a_final_event_is_an_unknown_outcome() -> None:
    progress = OperationProgress(
        action="account_sync",
        current_step="capture_holdings",
        steps=[_step("capture_holdings", "running")],
    )

    received = []
    with pytest.raises(ProgressStreamEndedEarly, match="not known"):
        for event in iter_progress_stream(_lines(progress_event(progress))):
            received.append(event)
    assert [event.event for event in received] == ["progress"]

    with pytest.raises(ProgressStreamEndedEarly):
        list(iter_progress_stream([]))

    # A final event cut off before its blank line never arrived.
    cut = result_event({"holdings_rows": 3}).split("\n")[:2]
    with pytest.raises(ProgressStreamEndedEarly):
        list(iter_progress_stream(cut))


def test_the_parser_accepts_lines_one_at_a_time_and_joins_split_data() -> None:
    parser = ProgressStreamParser()

    assert parser.feed("event: result") is None
    assert parser.feed('data: {"holdings_rows":') is None
    assert parser.feed("data: 3}") is None
    event = parser.feed("")

    assert event is not None and event.data == {"holdings_rows": 3}
    assert parser.finished
    assert parser.feed("event: progress") is None
    parser.close()


def _sync_app() -> FastAPI:
    app = FastAPI()
    known_account = "7d0c6d9e-5b1c-4a55-9b53-0d4b1a2f3c4d"

    def run_sync(account_uid: str) -> Iterator[OperationProgress | dict[str, object]]:
        steps = [_step("capture_holdings", "running"), _step("size_targets")]
        yield OperationProgress(action="account_sync", current_step="capture_holdings", steps=steps)
        steps = [_step("capture_holdings", "succeeded"), _step("size_targets", "running")]
        yield OperationProgress(action="account_sync", current_step="size_targets", steps=steps)
        if account_uid.endswith("ffff"):
            raise RuntimeError("venue said: token=secret-value")
        yield {"account_uid": account_uid, "holdings_rows": 3}

    def stream(account_uid: str) -> Iterator[str]:
        try:
            for item in run_sync(account_uid):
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
    def sync(account_uid: str, request: Request) -> object:
        if account_uid != known_account and not account_uid.endswith("ffff"):
            raise not_found("The account does not exist.")
        if accepts_progress_stream(request.headers.get("accept")):
            return progress_stream_response(stream(account_uid))
        *_, result = run_sync(account_uid)
        return result

    return app


def test_an_action_streams_progress_only_to_a_caller_that_asks() -> None:
    client = TestClient(_sync_app())
    path = "/v1/accounts/7d0c6d9e-5b1c-4a55-9b53-0d4b1a2f3c4d/actions/sync"

    plain = client.post(path)
    assert plain.headers["content-type"] == "application/json"
    assert plain.json() == {
        "account_uid": "7d0c6d9e-5b1c-4a55-9b53-0d4b1a2f3c4d",
        "holdings_rows": 3,
    }

    with client.stream("POST", path, headers={"Accept": PROGRESS_STREAM_MEDIA_TYPE}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(PROGRESS_STREAM_MEDIA_TYPE)
        assert response.headers["cache-control"] == "no-store"
        events = list(iter_progress_stream(response.iter_lines()))

    assert [event.event for event in events] == ["progress", "progress", "result"]
    assert [event.data.current_step for event in events[:2]] == [
        "capture_holdings",
        "size_targets",
    ]
    assert events[-1].data == plain.json()


def test_a_request_refused_before_the_work_starts_is_an_ordinary_http_error() -> None:
    client = TestClient(_sync_app())

    response = client.post(
        f"/v1/accounts/{uuid.uuid4()}/actions/sync",
        headers={"Accept": PROGRESS_STREAM_MEDIA_TYPE},
    )

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    assert response.json()["detail"]["code"] == "not_found"


def test_a_failure_after_the_stream_started_ends_it_with_a_sanitized_error_event() -> None:
    client = TestClient(_sync_app())
    path = "/v1/accounts/00000000-0000-4000-8000-00000000ffff/actions/sync"

    with client.stream("POST", path, headers={"Accept": PROGRESS_STREAM_MEDIA_TYPE}) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())

    events = list(iter_progress_stream(body.split("\n")))
    assert [event.event for event in events] == ["progress", "progress", "error"]
    assert events[-1].data.status_code == 503
    assert "secret-value" not in body


def test_a_streaming_action_lists_both_answers_in_openapi() -> None:
    operation = _sync_app().openapi()["paths"]["/v1/accounts/{account_uid}/actions/sync"]["post"]

    assert set(operation["responses"]["200"]["content"]) == {
        "application/json",
        PROGRESS_STREAM_MEDIA_TYPE,
    }
