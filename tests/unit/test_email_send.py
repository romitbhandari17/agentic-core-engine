import pytest

from mcp_servers.common import idempotency
from mcp_servers.email_comms import tools

ARGS = {"tenant_id": "acme", "invoice_number": "DP-1", "vendor_email": "vendor@example.com",
        "subject": "Discrepancy", "body": "Price differs."}


@pytest.fixture
def sent(monkeypatch):
    idempotency.reset()
    calls = []
    monkeypatch.setattr(tools, "_ses_send", lambda *a: calls.append(a) or "id-1")
    for name in ("IDEMPOTENCY_TABLE", "EMAIL_FROM", "EMAIL_TEST_RECIPIENT"):
        monkeypatch.delenv(name, raising=False)
    return calls


def draft():
    return tools.TOOLS.call("draft_vendor_dispute_email", ARGS)


def test_only_a_draft_without_a_sender(sent):
    assert draft()["status"] == "drafted" and not sent


def test_sends_once(sent, monkeypatch):
    monkeypatch.setenv("EMAIL_FROM", "ap@example.com")
    assert draft()["status"] == "sent"
    assert draft()["duplicate"] and len(sent) == 1
    assert sent[0][1] == "vendor@example.com"


def test_test_recipient_replaces_the_vendor(sent, monkeypatch):
    monkeypatch.setenv("EMAIL_FROM", "ap@example.com")
    monkeypatch.setenv("EMAIL_TEST_RECIPIENT", "me@example.com")
    assert draft()["sent_to"] == "me@example.com" and sent[0][1] == "me@example.com"


def test_refused_email_can_be_retried(sent, monkeypatch):
    monkeypatch.setenv("EMAIL_FROM", "ap@example.com")

    class Refused(Exception):
        response = {}

    def refuse(*a):
        raise Refused("not verified")

    monkeypatch.setattr(tools, "_ses_send", refuse)
    assert "not sent" in draft()["error"]
    monkeypatch.setattr(tools, "_ses_send", lambda *a: "id-2")
    assert draft()["status"] == "sent"
