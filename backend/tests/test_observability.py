"""Error reports must never carry what a customer wrote."""
import json
import logging

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from src.config import get_settings
from src.observability import JsonFormatter, setup_sentry

SECRET = "my card number is 4111-1111"


class Capture(Transport):
    def __init__(self):
        super().__init__()
        self.sent: list[str] = []

    def capture_envelope(self, envelope):
        self.sent.append(envelope.serialize().decode("utf-8", "replace"))


@pytest.fixture
def sentry(monkeypatch):
    monkeypatch.setattr(get_settings(), "sentry_dsn", "https://key@sentry.invalid/1")
    transport = Capture()
    assert setup_sentry(transport=transport)
    yield transport
    sentry_sdk.get_global_scope().set_client(None)


def test_sentry_is_off_without_a_dsn():
    assert get_settings().sentry_dsn == ""
    assert not setup_sentry()


def test_reports_carry_no_customer_text(sentry):
    logger = logging.getLogger("src.example")
    logger.info("customer wrote %s", SECRET)  # would become a breadcrumb
    sentry_sdk.set_context("item", {"text": SECRET})
    sentry_sdk.set_user({"email": SECRET})
    try:
        original_text = SECRET  # a local variable in the failing frame
        raise ValueError(f"could not parse: {original_text}")
    except ValueError:
        logger.exception(f"processing failed for {SECRET}")
        sentry_sdk.capture_exception()
    logger.error("rejected: %s", SECRET)
    sentry_sdk.capture_message(SECRET)
    sentry_sdk.flush()

    sent = "".join(sentry.sent)
    assert "ValueError" in sent and "test_observability.py" in sent
    assert "4111" not in sent  # frames are sent without source lines or variables


def test_log_lines_are_json():
    record = logging.LogRecord("src.x", logging.INFO, __file__, 1, "item %s", ("abc",), None)
    line = json.loads(JsonFormatter().format(record))
    assert line["message"] == "item abc" and line["level"] == "INFO"
