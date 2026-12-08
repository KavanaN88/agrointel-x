"""Structured logging with a per-request id. LOG_FORMAT=json emits one JSON object per line (CloudWatch Logs Insights
can query the fields). Authorization headers, tokens and request bodies are never logged by this module."""
import contextvars
import json
import logging
import sys

from .config import settings

request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


class _Json(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        d = {"ts": self.formatTime(r, "%Y-%m-%dT%H:%M:%S%z"), "level": r.levelname, "logger": r.name,
             "msg": r.getMessage(), "request_id": request_id.get()}
        if r.exc_info:
            d["exc"] = self.formatException(r.exc_info)
        return json.dumps(d, default=str)


def setup() -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(_Json() if settings.log_format == "json" else
                   logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s"))
    class _F(logging.Filter):
        def filter(self, r):
            r.request_id = request_id.get()
            return True
    h.addFilter(_F())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(logging.INFO)
