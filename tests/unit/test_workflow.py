from pathlib import Path

from tests.conftest import say
from tests.unit.test_isolation import event

SAMPLES = Path(__file__).resolve().parents[2] / "packs/ap_reconciliation/sample_docs"
CLEAN = """GSTIN 27AABCB1234F1Z8
Invoice No: BF/24-25/101   PO: PO-1001
BOLT-M8  M8 hex bolt  Qty 1000  Rate 4.50  Amount 4500.00
NUT-M8  M8 hex nut  Qty 1000  Rate 1.50  Amount 1500.00
Freight 200.00
IGST 18% 1080.00
TOTAL INR 7280.00
"""


def run(harness, document: str, card: str):
    harness.engine._load_attachment = lambda uri: document.encode()
    text = (SAMPLES / card).read_text()
    harness.kb.results = [{"content": {"text": text}, "metadata": {"tenant_id": "acme", "domain": "ap_contracts"}}]
    return harness.engine.handle_event(event(attachments=["s3://docs/acme/inbound/i.txt"]))


def test_clean_invoice_uses_no_model(harness) -> None:
    result = run(harness, CLEAN, "rate_card_bharat_fasteners.md")
    assert result.status == "completed" and "BILL-V-100" in result.text
    assert harness.bedrock.requests == [] and harness.cards == []


def test_disputed_invoice_uses_no_model_and_still_needs_approval(harness) -> None:
    result = run(harness, (SAMPLES / "invoice_DP-778.txt").read_text(), "rate_card_deccan_packaging.md")
    assert result.status == "pending_approval"
    assert harness.cards[0].actions[0].tool_name == "draft_vendor_dispute_email"
    done = harness.engine.resume(approval_id=result.approval_id, tenant_id="acme", approve=True, approver_id="u1")
    assert done.status == "completed" and harness.bedrock.requests == []


def test_rejection_uses_no_model(harness) -> None:
    result = run(harness, (SAMPLES / "invoice_DP-778.txt").read_text(), "rate_card_deccan_packaging.md")
    done = harness.engine.resume(approval_id=result.approval_id, tenant_id="acme", approve=False, approver_id="u1")
    assert done.status == "rejected" and harness.bedrock.requests == []


def test_unreadable_invoice_falls_back_to_the_model(harness) -> None:
    harness.bedrock.script = [say("{}"), say("What is the PO number?")]
    result = run(harness, "please pay us 500", "rate_card_bharat_fasteners.md")
    assert result.text == "What is the PO number?" and len(harness.bedrock.requests) == 2
