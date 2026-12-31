import json
import time
from email.message import EmailMessage
from io import BytesIO
from typing import Any

import pytest

from core.channels import email_router
from core.channels.email_router import Router, parse


class Failed(Exception):
    pass


class Table:
    class meta:
        class client:
            class exceptions:
                ConditionalCheckFailedException = Failed

    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}

    def get_item(self, Key: dict[str, str]) -> dict[str, Any]:
        item = self.items.get(Key["id"])
        return {"Item": dict(item)} if item else {}

    def put_item(self, Item: dict[str, Any], ConditionExpression: str, **kw: Any) -> None:
        old = self.items.get(Item["id"])
        ok = old is None if "attribute_not_exists" in ConditionExpression else (
            old and old["status"] == kw["ExpressionAttributeValues"][":s"])
        if not ok:
            raise Failed
        self.items[Item["id"]] = dict(Item)


class Aws:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.events: list[dict[str, Any]] = []
        self.ingestions = 0

    def put_object(self, Bucket: str, Key: str, Body: Any) -> None:
        self.objects[f"{Bucket}/{Key}"] = Body

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Body": BytesIO(self.objects[f"{Bucket}/{Key}"])}

    def delete_object(self, Bucket: str, Key: str) -> None:
        del self.objects[f"{Bucket}/{Key}"]

    def invoke_agent_runtime(self, payload: bytes, **_: Any) -> dict[str, Any]:
        self.events.append(json.loads(payload)["event"])
        return {"response": BytesIO(b"{}")}

    def converse(self, **_: Any) -> dict[str, Any]:
        return {"output": {"message": {"content": [{"text": "unknown"}]}}}

    def start_ingestion_job(self, **_: Any) -> None:
        self.ingestions += 1


def broken(*_: Any, **__: Any) -> Any:
    raise RuntimeError("boom")


GOOD = {"virus": "PASS", "spam": "PASS", "dmarc": "PASS"}


def setup(**config: Any) -> tuple[Router, Aws, Table]:
    aws, table = Aws(), Table()
    base = {"tenant_id": "acme", "mail_bucket": "mail", "documents_bucket": "docs", "model_id": "m",
            "agent_runtime_arn": "arn", "knowledge_base_id": "kb", "data_source_id": "ds",
            "addresses": {"invoices": "invoices@ap.x.com", "support": "help@ap.x.com"},
            "allowed_senders": {"invoices": ["@vendor.com"]}}
    return Router({**base, **config}, s3=aws, table=table, agent=aws, bedrock=aws, kb=aws), aws, table


def send(router: Router, aws: Aws, message_id: str = "m1", to: str = "invoices@ap.x.com",
         sender: str = "bills@vendor.com", subject: str = "Invoice 7", file: str | None = "invoice_7.txt",
         verdicts: dict[str, str] = GOOD, reply_to: str = "",
         data: bytes = b"data") -> str:
    message = EmailMessage()
    message["From"], message["Subject"], message["Message-ID"] = sender, subject, f"<{message_id}@x>"
    if reply_to:
        message["References"] = f"<{reply_to}@x>"
    message.set_content("Please see attached.")
    if file:
        message.add_attachment(data, maintype="text", subtype="plain", filename=file)
    aws.objects[f"mail/raw/{message_id}"] = message.as_bytes()
    return router.receive(message_id, [to], verdicts)


def test_invoice_from_allowed_sender_reaches_the_agent_once() -> None:
    router, aws, _ = setup()
    assert send(router, aws) == "done"
    assert send(router, aws) == "duplicate"
    assert [e["use_case_id"] for e in aws.events] == ["ap_reconciliation"]
    assert aws.events[0]["attachments"][0].startswith("s3://docs/acme/inbound/")


def test_unknown_or_unverified_sender_is_held() -> None:
    router, aws, table = setup()
    assert send(router, aws, sender="x@other.com") == "held"
    assert send(router, aws, "m2", verdicts={**GOOD, "dmarc": "GRAY"}) == "held"
    assert send(router, aws, "m3", verdicts={**GOOD, "virus": "FAIL"}) == "rejected"
    assert not aws.events and table.items["m1"]["reason"] == "sender is not on the allowed list"


def test_rate_card_waits_for_a_person() -> None:
    router, aws, _ = setup()
    assert send(router, aws, subject="New rate card", file="rates.txt") == "held"
    assert not aws.ingestions
    assert router.release("m1", True, None, "lead") == "done"
    assert aws.ingestions == 1 and "docs/knowledge/acme/ap_contracts/rates.txt" in aws.objects
    assert router.release("m1", True, None, "lead") == "not waiting"


def test_unclear_mail_is_held_until_someone_says_what_it_is() -> None:
    router, aws, _ = setup()
    assert send(router, aws, subject="Hello", file="scan.txt") == "held"
    assert router.release("m1", True, None, "lead") == "choose what this is"
    assert router.release("m1", True, "invoice", "lead") == "done"


def test_subject_filter_leaves_other_apps_mail_alone() -> None:
    router, aws, table = setup(subject_filters={"invoices": ["invoice"]})
    assert send(router, aws, subject="Leave request") == "ignored"
    assert "mail/raw/m1" not in aws.objects and not table.items


def test_support_replies_stay_in_one_conversation_per_customer() -> None:
    router, aws, _ = setup()
    kwargs = {"to": "help@ap.x.com", "file": None, "subject": "Where is SO-5513?"}
    send(router, aws, "a", sender="v@c.com", **kwargs)
    send(router, aws, "b", sender="v@c.com", reply_to="a", **kwargs)
    send(router, aws, "c", sender="other@c.com", reply_to="a", **kwargs)
    first, reply, other = [e["session_id"] for e in aws.events]
    assert first == reply != other


def test_one_address_is_shared_by_subject() -> None:
    shared = {"invoices": "hi@ap.x.com", "support": "hi@ap.x.com"}
    router, aws, _ = setup(addresses=shared, subject_filters={"invoices": ["invoice"]})
    assert send(router, aws, "a", to="hi@ap.x.com") == "done"
    assert send(router, aws, "b", to="hi@ap.x.com", subject="Damaged kettle", file=None) == "done"
    assert [e["use_case_id"] for e in aws.events] == ["ap_reconciliation", "customer_support"]


def test_shared_address_with_unclear_subject_is_held_for_a_choice() -> None:
    router, aws, _ = setup(addresses={"invoices": "hi@ap.x.com", "support": "hi@ap.x.com"})
    assert send(router, aws, to="hi@ap.x.com") == "held"
    assert router.release("m1", True, "ticket", "lead") == "done"
    assert aws.events[0]["use_case_id"] == "customer_support"


def test_customer_who_mentions_an_invoice_can_be_moved_to_support() -> None:
    router, aws, _ = setup(addresses={"invoices": "hi@ap.x.com", "support": "hi@ap.x.com"},
                           subject_filters={"invoices": ["invoice"]})
    assert send(router, aws, to="hi@ap.x.com", sender="v@c.com", subject="My invoice is wrong", file=None) == "held"
    assert router.release("m1", True, "ticket", "lead") == "done"


def test_clients_own_words_decide_the_type() -> None:
    router, aws, table = setup(keywords={"sop": ["rulebook"]})
    assert send(router, aws, subject="Finance rulebook", file="doc.txt") == "held"
    assert table.items["m1"]["kind"] == "policy"


def test_failed_agent_call_is_shown_and_can_be_retried() -> None:
    router, aws, table = setup()
    working, aws.invoke_agent_runtime = aws.invoke_agent_runtime, broken
    assert send(router, aws) == "failed"
    assert table.items["m1"]["status"] == "FAILED" and "boom" in table.items["m1"]["reason"]
    aws.invoke_agent_runtime = working
    assert router.release("m1", True, None, "lead") == "done" and len(aws.events) == 1


def test_stuck_email_can_be_retried_only_after_a_while() -> None:
    router, aws, table = setup()
    send(router, aws)
    table.items["m1"].update(status="RECEIVED", updated_at=int(time.time()))
    assert router.release("m1", True, None, "lead") == "not waiting"
    table.items["m1"]["updated_at"] -= 1000
    assert router.release("m1", True, None, "lead") == "done"


def test_rejected_held_email_goes_nowhere() -> None:
    router, aws, table = setup()
    send(router, aws, sender="x@other.com")
    assert router.release("m1", False, None, "lead") == "rejected"
    assert table.items["m1"]["approver"] == "lead" and not aws.events
    assert router.release("m1", True, "invoice", "lead") == "not waiting"


def test_html_only_email_is_read_as_text() -> None:
    message = EmailMessage()
    message["From"], message["Subject"] = "v@c.com", "Hi"
    message.set_content("<style>p{}</style><p>Where is &amp; SO-5513?</p>", subtype="html")
    assert parse(message.as_bytes())["body"] == "Where is & SO-5513?"


def test_oversized_or_missing_invoice_attachment_is_held() -> None:
    router, aws, table = setup()
    assert send(router, aws, data=b"x" * 4_500_001) == "held"
    assert table.items["m1"]["reason"] == "an attachment is too large to read"
    assert send(router, aws, "m2", file=None) == "held" and not aws.events


@pytest.mark.parametrize("answer, outcome", [("Invoice.", "done"), ("probably an invoice", "held"), (None, "held")])
def test_model_decides_only_with_a_clear_answer(answer: str | None, outcome: str) -> None:
    router, aws, _ = setup()
    aws.converse = broken if answer is None else (
        lambda **_: {"output": {"message": {"content": [{"text": answer}]}}})
    assert send(router, aws, subject="Hello", file="scan.txt") == outcome


def test_unsupported_document_is_not_indexed() -> None:
    router, aws, _ = setup()
    send(router, aws, subject="Price list", file="rates.exe")
    assert router.release("m1", True, None, "lead") == "held" and not aws.ingestions


def test_busy_knowledge_base_can_be_retried() -> None:
    router, aws, table = setup()
    send(router, aws, subject="Price list", file="rates.txt")
    working, aws.start_ingestion_job = aws.start_ingestion_job, broken
    assert router.release("m1", True, None, "lead") == "failed"
    aws.start_ingestion_job = working
    assert router.release("m1", True, None, "lead") == "done" and aws.ingestions == 1


def test_unknown_character_set_does_not_stop_an_email() -> None:
    router, aws, _ = setup()
    send(router, aws, file="invoice.txt")
    aws.objects["mail/raw/m2"] = (b"From: bills@vendor.com\nSubject: Invoice\n"
                                  b"Content-Type: text/plain; charset=no-such-charset\n\nhello")
    assert router.receive("m2", ["invoices@ap.x.com"], GOOD) == "held"  # no attachment, but recorded


def test_unreadable_email_still_reaches_a_person(monkeypatch: pytest.MonkeyPatch) -> None:
    router, aws, table = setup()
    aws.objects["mail/raw/m1"] = b"broken"
    monkeypatch.setattr(email_router, "parse", broken)
    assert router.receive("m1", ["invoices@ap.x.com"], GOOD) == "held"
    assert table.items["m1"]["reason"] == "could not read this email" and not aws.events
    assert router.release("m1", True, "invoice", "lead") == "failed"  # stays listed, not lost


def test_ses_event_is_read_correctly(monkeypatch: pytest.MonkeyPatch) -> None:
    router, aws, _ = setup()
    monkeypatch.setattr(email_router, "build", lambda: router)
    send(router, aws)  # stores the raw message
    receipt = {"recipients": ["invoices@ap.x.com"], **{f"{k}Verdict": {"status": v} for k, v in GOOD.items()}}
    event = {"Records": [{"ses": {"mail": {"messageId": "m1"}, "receipt": receipt}}]}
    assert email_router.handler(event, None) == {"status": "duplicate"}
