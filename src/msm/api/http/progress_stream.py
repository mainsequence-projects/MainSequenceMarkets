"""Progress events on the response of a long request.

A caller that wants progress sends the action's own request with
``Accept: text/event-stream``. A connector that supports it answers ``200`` with
an event stream instead of its ordinary JSON body:

- zero or more ``progress`` events, each a whole ``OperationProgress``;
- then exactly one final event: ``result``, whose data is the body the action
  answers without the stream, or ``error``, whose data is a
  ``ProgressStreamError``.

A request refused before the work starts is answered as the ordinary HTTP
error, not as a stream. A stream that ends without a final event tells the
caller nothing about the outcome: ``ProgressStreamParser.close`` raises
``ProgressStreamEndedEarly``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterable, Iterable, Iterator
from typing import Any, Literal

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import Field, field_validator, model_validator

from ._base import HttpContractModel
from .errors import api_http_error
from .operations import ObservableOperation, OperationStep

PROGRESS_STREAM_MEDIA_TYPE = "text/event-stream"
PROGRESS_EVENT = "progress"
RESULT_EVENT = "result"
ERROR_EVENT = "error"

ProgressStreamEventType = Literal["progress", "result", "error"]


class OperationProgress(HttpContractModel):
    """Where a running action is: its ordered steps and the one in progress.

    Every ``progress`` event carries the whole snapshot. A later one replaces
    the earlier one.
    """

    action: str = Field(pattern=r".*\S.*")
    operation_uid: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f-]{36}$",
        description=(
            "Set when the action records an operation the caller can read on "
            "`GET /v1/operations/{operation_uid}` if the stream is lost."
        ),
    )
    current_step: str | None = None
    steps: list[OperationStep] = Field(min_length=1)
    message: str | None = Field(default=None, pattern=r".*\S.*")

    @field_validator("steps")
    @classmethod
    def validate_unique_step_keys(cls, value: list[OperationStep]) -> list[OperationStep]:
        keys = [step.key for step in value]
        if len(keys) != len(set(keys)):
            raise ValueError("Progress step keys must be unique.")
        return value

    @model_validator(mode="after")
    def validate_current_step(self) -> OperationProgress:
        running = [step.key for step in self.steps if step.status == "running"]
        if len(running) > 1:
            raise ValueError("Progress has at most one running step.")
        if running and self.current_step != running[0]:
            raise ValueError("current_step must name the running step.")
        if not running and self.current_step is not None:
            raise ValueError("current_step is set only while a step is running.")
        return self

    @classmethod
    def from_operation(
        cls,
        operation: ObservableOperation[Any, Any],
        *,
        message: str | None = None,
    ) -> OperationProgress:
        """Project an ``ObservableOperation`` to its progress, without request or result."""

        running = next((step.key for step in operation.steps if step.status == "running"), None)
        return cls(
            action=operation.action,
            operation_uid=operation.operation_uid,
            current_step=running,
            steps=[step.model_copy(deep=True) for step in operation.steps],
            message=message,
        )


class ProgressStreamError(HttpContractModel):
    """The HTTP error an action would have answered, sent as the final ``error`` event.

    ``detail`` is the ``detail`` of that error's body, unchanged: an
    ``ApiErrorDetail`` in the shared error contract.
    """

    status_code: int = Field(ge=400, le=599)
    detail: Any


class ProgressStreamEvent(HttpContractModel):
    """One parsed event of a progress stream."""

    event: ProgressStreamEventType
    data: Any

    @property
    def is_final(self) -> bool:
        return self.event != PROGRESS_EVENT


class ProgressStreamEndedEarly(RuntimeError):
    """The stream ended without a ``result`` or ``error`` event.

    The outcome of the action is not known. It is neither a failure nor a
    reason to send the action again.
    """


def accepts_progress_stream(accept: str | None) -> bool:
    """Whether an ``Accept`` header asks for the event stream by name.

    ``*/*`` and ``text/*`` do not count: a caller gets the stream only when it
    names ``text/event-stream`` with a quality above zero.
    """

    for media_range in (accept or "").split(","):
        media_type, *parameters = (part.strip() for part in media_range.split(";"))
        if media_type.lower() != PROGRESS_STREAM_MEDIA_TYPE:
            continue
        quality = 1.0
        for parameter in parameters:
            name, _, value = parameter.partition("=")
            if name.strip().lower() == "q":
                try:
                    quality = float(value.strip())
                except ValueError:
                    quality = 0.0
        if quality > 0:
            return True
    return False


def progress_event(progress: OperationProgress) -> str:
    """Frame one ``progress`` event."""

    return _frame(PROGRESS_EVENT, progress.model_dump(mode="json"))


def result_event(body: Any) -> str:
    """Frame the final ``result`` event from the body the action answers without the stream."""

    return _frame(RESULT_EVENT, jsonable_encoder(body))


def error_event(exc: Exception) -> str:
    """Frame the final ``error`` event from the exception the action would have raised.

    The exception goes through ``api_http_error`` first, so an unexpected failure
    is sanitized exactly as it is outside a stream.
    """

    http_error: HTTPException = api_http_error(exc)
    error = ProgressStreamError(
        status_code=http_error.status_code,
        detail=jsonable_encoder(http_error.detail),
    )
    return _frame(ERROR_EVENT, error.model_dump(mode="json"))


def progress_stream_response(events: Iterable[str] | AsyncIterable[str]) -> StreamingResponse:
    """Answer framed events as ``text/event-stream`` that no cache may store."""

    return StreamingResponse(
        events,
        media_type=PROGRESS_STREAM_MEDIA_TYPE,
        headers={"Cache-Control": "no-store"},
    )


class ProgressStreamParser:
    """Turn the lines of a progress stream into events, for a caller.

    Feed it the response's lines without their line endings, as HTTP clients
    yield them. ``feed`` returns an event when a line completes one. Call
    ``close`` when the response ends: it raises ``ProgressStreamEndedEarly``
    unless a final event arrived.
    """

    def __init__(self) -> None:
        self._event: str | None = None
        self._data: list[str] = []
        self._finished = False

    @property
    def finished(self) -> bool:
        return self._finished

    def feed(self, line: str) -> ProgressStreamEvent | None:
        if self._finished:
            return None
        if line == "":
            return self._dispatch()
        if line.startswith(":"):
            return None
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            self._event = value
        elif field == "data":
            self._data.append(value)
        return None

    def close(self) -> None:
        if not self._finished:
            raise ProgressStreamEndedEarly(
                "The progress stream ended without a result or an error. "
                "The outcome of the action is not known."
            )

    def _dispatch(self) -> ProgressStreamEvent | None:
        event, data = self._event, self._data
        self._event, self._data = None, []
        if event not in (PROGRESS_EVENT, RESULT_EVENT, ERROR_EVENT) or not data:
            return None
        payload = json.loads("\n".join(data))
        if event == PROGRESS_EVENT:
            payload = OperationProgress.model_validate(payload)
        elif event == ERROR_EVENT:
            payload = ProgressStreamError.model_validate(payload)
        parsed = ProgressStreamEvent(event=event, data=payload)
        self._finished = parsed.is_final
        return parsed


def iter_progress_stream(lines: Iterable[str]) -> Iterator[ProgressStreamEvent]:
    """Yield the events of a progress stream and stop after its final event.

    Raises ``ProgressStreamEndedEarly`` when the lines end without one.
    """

    parser = ProgressStreamParser()
    for line in lines:
        event = parser.feed(line)
        if event is not None:
            yield event
            if parser.finished:
                return
    parser.close()


def _frame(event: str, data: Any) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


__all__ = [
    "ERROR_EVENT",
    "PROGRESS_EVENT",
    "PROGRESS_STREAM_MEDIA_TYPE",
    "RESULT_EVENT",
    "OperationProgress",
    "ProgressStreamEndedEarly",
    "ProgressStreamError",
    "ProgressStreamEvent",
    "ProgressStreamEventType",
    "ProgressStreamParser",
    "accepts_progress_stream",
    "error_event",
    "iter_progress_stream",
    "progress_event",
    "progress_stream_response",
    "result_event",
]
