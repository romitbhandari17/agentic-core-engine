import json
from pathlib import Path

import pytest

from mcp_servers.email_comms.tools import TOOLS as EMAIL
from mcp_servers.erp_zoho.tools import FIXTURES, TOOLS as ERP

CLEAN = FIXTURES["invoices"]["BF/24-25/101"]
BAD = FIXTURES["invoices"]["DP-778"]


def match(invoice: dict, **extra: object) -> dict:
    return ERP.call("match_invoice", {"tenant_id": "acme", **invoice, **extra})


def test_clean_three_way_match() -> None:
    result = match(CLEAN)
    assert result["clean_match"] and result["discrepancies"] == [] and result["max_price_variance_pct"] == 0


def test_price_and_quantity_mismatch() -> None:
    result = match(BAD)
    assert not result["clean_match"]
    assert {d["type"] for d in result["discrepancies"]} == {"price_variance", "short_receipt"}


def test_split_lines_cannot_hide_over_billing() -> None:
    lines = [{"sku": "BOLT-M8", "quantity": 600, "unit_price": 4.5}] * 2
    result = match({**CLEAN, "lines": lines, "tax_amount": 972.0, "total_amount": 6572.0})
    assert "short_receipt" in {d["type"] for d in result["discrepancies"]}


def test_wrong_vendor_is_flagged() -> None:
    assert not match(CLEAN, vendor_gstin="29AAGFD5678K1ZS")["clean_match"]


def test_draft_bill_is_idempotent_per_tenant_and_invoice() -> None:
    args = {"tenant_id": "acme", **{k: v for k, v in CLEAN.items() if k != "vendor_gstin"}}
    assert ERP.call("create_draft_bill", args)["duplicate"] is False
    assert ERP.call("create_draft_bill", args)["duplicate"] is True
    assert ERP.call("create_draft_bill", {**args, "tenant_id": "other"})["duplicate"] is False


def test_invalid_input_is_an_error_not_a_crash() -> None:
    assert "error" in ERP.call("get_purchase_order", {"po_number": "PO-1001"})
    assert "error" in EMAIL.call("send_approved_email", {"tenant_id": "acme", "draft_id": "x", "extra": 1})


@pytest.mark.parametrize("toolset", [ERP, EMAIL])
def test_committed_gateway_schema_is_current(toolset) -> None:
    path = Path(__file__).parents[2] / "mcp_servers" / toolset.name / "tool_schema.json"
    assert json.loads(path.read_text()) == toolset.gateway_schema()
