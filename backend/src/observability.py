"""
Logs and error reporting.

Logs are one JSON object per line (LOG_FORMAT=text for plain lines).
Sentry is off unless SENTRY_DSN is set. What it receives is built from a short
list of safe fields, so that customer text cannot be part of it: no messages, no
exception texts, no local variables, no request data, no breadcrumbs.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

from src.config import get_settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def setup_logging() -> None:
    """One handler on the root logger. Does nothing when it is already there."""
    root = logging.getLogger()
    if any(getattr(h, "nexus", False) for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.nexus = True
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        if get_settings().log_format == "text" else JsonFormatter()
    )
    root.addHandler(handler)
    root.setLevel(get_settings().log_level.upper())
    # These log request addresses and, at debug level, what is sent to the model.
    for name in ("httpx", "httpcore", "openai", "groq"):
        logging.getLogger(name).setLevel(logging.WARNING)


def scrub(event: dict, hint: dict | None = None) -> dict:
    """Keep the type and place of an error; drop everything that can hold text."""
    safe = {key: event[key] for key in
            ("event_id", "timestamp", "platform", "level", "logger", "release",
             "environment", "server_name", "sdk", "modules") if key in event}
    values = (event.get("exception") or {}).get("values") or []
    if values:
        safe["exception"] = {"values": [{
            "type": value.get("type"),
            "module": value.get("module"),
            "stacktrace": {"frames": [
                {k: frame[k] for k in ("filename", "function", "module", "lineno", "in_app")
                 if k in frame}
                for frame in (value.get("stacktrace") or {}).get("frames", [])
            ]},
        } for value in values]}
    else:
        safe["message"] = f"Error logged by {event.get('logger', 'the application')}"
    return safe


def setup_sentry(**overrides) -> bool:
    settings = get_settings()
    if not settings.sentry_dsn:
        return False
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        release=settings.render_git_commit or None,
        before_send=scrub,
        before_breadcrumb=lambda crumb, hint: None,
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=None,      # no performance data, it can carry text
        auto_session_tracking=False,
        auto_enabling_integrations=False,
        **overrides,
    )
    return True
