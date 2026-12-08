"""Per-request UI diagnostics. Emit only operational metadata, never request or model text."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

_active = ContextVar("question_trace", default=None)


@contextmanager
def capture():
    events = []
    token = _active.set(events)
    try:
        yield events
    finally:
        _active.reset(token)


@contextmanager
def step(stage, state="Done"):
    event = {"stage": stage, "state": state, "detail": ""}
    events = _active.get()
    if events is not None:
        events.append(event)
    start = perf_counter()
    try:
        yield event
    except Exception:
        event.update(state="Failed", detail="Stage did not complete.")
        raise
    finally:
        event["durationMs"] = round((perf_counter() - start) * 1000, 1)
