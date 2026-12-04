"""Terminal logging for the backend: one line per step of a request, all tagged with the request id.

uvicorn only configures its own loggers, so `setup()` gives the application ones (pipeline, orch, api) a handler.
LOG_LEVEL=DEBUG|INFO|WARNING overrides the default (INFO)."""
import contextvars
import logging
import os

request_id = contextvars.ContextVar("request_id", default="-")


class _Tag(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.rid = request_id.get()
        return True


def setup() -> None:
    handler = logging.StreamHandler()
    handler.addFilter(_Tag())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s [%(rid)s] %(name)s | %(message)s", "%H:%M:%S"))
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    for name in ("api", "pipeline", "orch"):
        lg = logging.getLogger(name)
        lg.handlers[:] = [handler]
        lg.setLevel(level)
        lg.propagate = False
