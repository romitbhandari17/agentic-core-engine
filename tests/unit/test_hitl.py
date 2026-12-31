import hashlib
import hmac

import pytest

from core.channels.callback_lambda import verify_slack
from core.channels.slack_teams_adapter import render_slack
from core.engine.errors import ApprovalError, SecurityError
from mcp_servers.erp_zoho.tools import FIXTURES
from tests.conftest import say, tool_use
from tests.unit.test_isolation import event

CLEAN = FIXTURES["invoices"]["BF/24-25/101"]
BILL = {k: v for k, v in CLEAN.items() if k != "vendor_gstin"}
DRAFT = {"invoice_number": "DP-778", "vendor_email": "billing@deccanpack.example", "subject": "Dispute", "body": "Short."}


def tool_calls(harness) -> list[str]:
    return [r["detail"] for r in harness.audit.records if r["kind"] == "tool_call"]


def pause(harness, script=None) -> str:
    harness.bedrock.script = script or [tool_use("draft_vendor_dispute_email", DRAFT)]
    result = harness.engine.handle_event(event())
    assert result.status == "pending_approval"
    return result.approval_id


def test_pause_then_resume_executes_once(harness) -> None:
    approval_id = pause(harness)
    assert tool_calls(harness) == [] and len(harness.cards) == 1
    harness.bedrock.script = [say("Drafted.")]
    result = harness.engine.resume(approval_id=approval_id, tenant_id="acme", approve=True, approver_id="u1")
    assert result.status == "completed" and len(tool_calls(harness)) == 1
    assert harness.approvals.items[approval_id]["status"] == "COMPLETED"
    with pytest.raises(ApprovalError):
        harness.engine.resume(approval_id=approval_id, tenant_id="acme", approve=True, approver_id="u1")
    assert len(tool_calls(harness)) == 1


def test_rejection_never_executes(harness) -> None:
    approval_id = pause(harness)
    harness.bedrock.script = [say("Understood.")]
    result = harness.engine.resume(approval_id=approval_id, tenant_id="acme", approve=False, approver_id="u1")
    assert result.status == "rejected" and tool_calls(harness) == []


def test_other_tenant_cannot_approve(harness) -> None:
    approval_id = pause(harness)
    with pytest.raises(SecurityError):
        harness.engine.resume(approval_id=approval_id, tenant_id="evil", approve=True, approver_id="u1")


def test_expired_approval_is_refused(harness) -> None:
    approval_id = pause(harness)
    harness.approvals.items[approval_id]["expires_at"] = 0
    with pytest.raises(ApprovalError):
        harness.engine.resume(approval_id=approval_id, tenant_id="acme", approve=True, approver_id="u1")


def test_engine_overrides_model_supplied_tenant(harness) -> None:
    pause(harness, [tool_use("draft_vendor_dispute_email", {**DRAFT, "tenant_id": "evil"})])
    assert harness.cards[0].actions[0].arguments["tenant_id"] == "acme"
    specs = harness.bedrock.requests[0]["toolConfig"]["tools"]
    assert all("tenant_id" not in s["toolSpec"]["inputSchema"]["json"]["properties"] for s in specs)


def test_small_clean_match_is_auto_approved(harness) -> None:
    harness.bedrock.script = [tool_use("match_invoice", CLEAN), tool_use("create_draft_bill", BILL, "t2"), say("Done.")]
    assert harness.engine.handle_event(event()).status == "completed"
    assert harness.cards == [] and len(tool_calls(harness)) == 2


@pytest.mark.parametrize("changed", [{"total_amount": 9999.0}, {"lines": CLEAN["lines"][:1]}])
def test_bill_differing_from_match_needs_approval(harness, changed) -> None:
    pause(harness, [tool_use("match_invoice", CLEAN), tool_use("create_draft_bill", {**BILL, **changed}, "t2")])


def test_bill_without_match_needs_approval(harness) -> None:
    pause(harness, [tool_use("create_draft_bill", BILL)])


def test_duplicate_event_is_not_reprocessed(harness) -> None:
    first = pause(harness)
    again = harness.engine.handle_event(event())
    assert again.approval_id == first and len(harness.cards) == 1


def test_attachment_is_extracted_and_search_is_filtered(harness) -> None:
    harness.bedrock.script = [say('{"invoice_number": "DP-778"}'),
                              tool_use("search_knowledge_base", {"query": "rate card"}), say("ok")]
    harness.engine.handle_event(event(attachments=["s3://docs/acme/inbound/i.pdf"]))
    search = harness.kb.requests[0]["retrievalConfiguration"]["vectorSearchConfiguration"]
    assert search["filter"]["andAll"][0]["equals"]["value"] == "acme"
    assert search["overrideSearchType"] == "HYBRID"


def test_slack_card_and_signature(harness) -> None:
    pause(harness)
    assert render_slack(harness.cards[0])["blocks"][-1]["type"] == "actions"
    signature = "v0=" + hmac.new(b"s", b"v0:1000:body", hashlib.sha256).hexdigest()
    assert verify_slack("s", "1000", "body", signature, now=1001)
    assert not verify_slack("s", "1000", "tampered", signature, now=1001)
    assert not verify_slack("s", "1000", "body", signature, now=9999)
