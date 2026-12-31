import pytest
from tests.conftest import Harness, say, tool_use

from core.engine.mcp_registry import LocalRegistry
from core.schemas.event import UniversalInboundEvent
from mcp_servers.order_system.tools import TOOLS as ORDERS
from scripts.process_support_inbox import ticket_event


def support(harness: Harness, actor: str = "asha@example.com"):
    harness.engine._registry = LocalRegistry(["helpdesk", "order_system"])
    return harness.engine.handle_event(UniversalInboundEvent(
        event_id="e1", tenant_id="acme", use_case_id="customer_support", channel="email",
        session_id="s1", actor_id=actor, text_content="A ticket."))


def outputs(harness: Harness) -> str:
    return str(harness.bedrock.requests[-1]["messages"])


def test_model_cannot_read_another_customers_order(harness: Harness) -> None:
    harness.bedrock.script = [
        tool_use("get_order", {"order_id": "SO-5513", "customer_email": "vikram@example.com"}), say("done")]
    support(harness)
    assert "no such order for this customer" in outputs(harness)
    assert "TRK-88214" not in outputs(harness)


def test_model_never_sees_engine_fields(harness: Harness) -> None:
    harness.bedrock.script = [say("done")]
    support(harness)
    assert "customer_email" not in str(harness.bedrock.requests[0]["toolConfig"])


def test_status_reply_needs_no_approval(harness: Harness) -> None:
    harness.bedrock.script = [
        tool_use("send_status_reply", {"ticket_id": "someone-else", "order_id": "SO-5513"}), say("done")]
    assert support(harness, "vikram@example.com").status == "completed"
    assert "TRK-88214" in outputs(harness)
    assert "'ticket_id': 's1'" in str(harness.audit.records) or '"ticket_id": "s1"' in str(harness.audit.records)
    assert "someone-else" not in str([r for r in harness.audit.records if r["kind"] == "tool_call"])


def test_refund_waits_for_approval(harness: Harness) -> None:
    harness.bedrock.script = [
        tool_use("create_refund", {"order_id": "SO-5512", "amount": 2499, "reason": "damaged"}), say("done")]
    result = support(harness)
    assert result.status == "pending_approval"
    harness.engine.resume(approval_id=result.approval_id, tenant_id="acme", approve=True, approver_id="lead")
    assert "RF-SO-5512" in outputs(harness)


def test_written_reply_waits_for_approval(harness: Harness) -> None:
    harness.bedrock.script = [tool_use("send_reply", {"body": "Hello"})]
    assert support(harness).status == "pending_approval"


def test_refund_rules() -> None:
    base = {"tenant_id": "acme", "customer_email": "asha@example.com", "order_id": "SO-5512", "reason": "damaged"}
    assert "more than" in ORDERS.call("create_refund", {**base, "amount": 2500})["error"]
    assert ORDERS.call("create_refund", {**base, "amount": 2499})["duplicate"] is False
    assert ORDERS.call("create_refund", {**base, "amount": 2499})["duplicate"] is True
    assert "already has a refund" in ORDERS.call("create_replacement", base)["error"]
    late = {**base, "customer_email": "meera@example.com", "order_id": "SO-5514", "amount": 100}
    assert "more than 7 days" in ORDERS.call("create_refund", late)["error"]


def test_ticket_file_becomes_an_event(tmp_path) -> None:
    path = tmp_path / "T-1.txt"
    path.write_text("From: Asha <Asha@Example.com>\nSubject: Hi\n\nWhere is SO-5512?\n")
    event = UniversalInboundEvent(**ticket_event(path, "acme"))
    assert event.actor_id == "asha@example.com" and event.session_id.startswith("T-1-")
    assert "Where is SO-5512?" in event.text_content
    path.write_text("no sender")
    with pytest.raises(ValueError):
        ticket_event(path, "acme")
