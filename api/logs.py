"""Terminal logging for the backend. One block per request (see docs/running-locally.md, "Backend logs").

uvicorn only configures its own loggers, so `setup()` gives the application ones (pipeline, orch, api) a handler.
Messages carry their own layout; only warnings and errors get a prefix. LOG_LEVEL=WARNING silences the request blocks."""
import logging
import os


class _Plain(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        return text if record.levelno < logging.WARNING else f"  !! {record.levelname}: {text}"


def setup() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(_Plain("%(message)s"))
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    for name in ("api", "pipeline", "orch"):
        lg = logging.getLogger(name)
        lg.handlers[:] = [handler]
        lg.setLevel(level)
        lg.propagate = False
