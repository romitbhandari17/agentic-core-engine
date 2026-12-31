"""Live ERP path against a fake Zoho; no network."""

import json
from urllib.parse import urlsplit

import pytest

from mcp_servers.common import idempotency
from mcp_servers.erp_zoho import tools
from mcp_servers.erp_zoho.zoho import ZohoClient

ORDER = {"purchaseorder_id": "900", "purchaseorder_number": "PO-1", "status": "open", "vendor_id": "55",
         "currency_code": "INR", "custom_fields": [{"label": "Freight", "value": 200}],
         "line_items": [{"line_item_id": "L1", "item_id": "I1", "sku": "BOLT", "quantity": 100, "rate": 5,
                         "tax_percentage": 18, "tax_id": "T1", "account_id": "A1"}]}


class FakeZoho:
    def __init__(self):
        self.bills, self.posted, self.fail_post = [], [], False

    def __call__(self, method, url, headers, body):
        path = urlsplit(url).path
        if path == "/oauth/v2/token":
            return 200, {"access_token": "t", "expires_in": 3600}
        if method == "POST":
            if self.fail_post:
                return 400, {"code": 1, "message": "rejected"}
            self.posted.append(json.loads(body))
            self.bills.append({"bill_id": "B1", "vendor_id": "55", "bill_number": "INV-1", "status": "open"})
            return 201, {"code": 0, "bill": {**self.bills[-1], "total": 790}}
        receives = [{"receive_number": "GRN-1", "line_items": [{"item_id": "I1", "quantity": 100}]}]
        return 200, {
            "/books/v3/purchaseorders": {"code": 0, "purchaseorders": [ORDER]},
            "/books/v3/purchaseorders/900": {"code": 0, "purchaseorder": json.loads(json.dumps(ORDER))},
            "/inventory/v1/purchaseorders": {"code": 0, "purchaseorders": [ORDER]},
            "/inventory/v1/purchaseorders/900": {"code": 0, "purchaseorder": {"purchasereceives": receives}},
            "/books/v3/contacts/55": {"code": 0, "contact": {"contact_name": "Acme", "gst_no": "G1"}},
            "/books/v3/bills": {"code": 0, "bills": self.bills},
        }[path]


BILL = {"tenant_id": "t", "invoice_number": "INV-1", "po_number": "PO-1", "freight": 200, "tax_amount": 90,
        "total_amount": 790, "lines": [{"sku": "BOLT", "quantity": 100, "unit_price": 5}]}


@pytest.fixture
def zoho(monkeypatch):
    fake = FakeZoho()
    keys = {"client_id": "a", "client_secret": "b", "refresh_token": "c"}
    monkeypatch.setenv("MOCK_ERP", "false")
    monkeypatch.setenv("ZOHO_ALLOW_BILL_CREATION", "true")
    monkeypatch.delenv("IDEMPOTENCY_TABLE", raising=False)
    monkeypatch.setattr(tools, "_live", ZohoClient("1", "in", secret=lambda: keys, http=fake))
    idempotency.reset()
    return fake


def test_match_against_zoho(zoho):
    result = tools.TOOLS.call("match_invoice", {**BILL, "vendor_gstin": "G1"})
    assert result["clean_match"], result


def test_bill_is_created_once(zoho):
    first = tools.TOOLS.call("create_draft_bill", BILL)
    second = tools.TOOLS.call("create_draft_bill", BILL)
    assert (first["duplicate"], second["duplicate"], len(zoho.posted)) == (False, True, 1)
    assert zoho.posted[0]["line_items"][0]["purchaseorder_item_id"] == "L1"


def test_failed_create_can_be_retried(zoho):
    zoho.fail_post = True
    assert "rejected" in tools.TOOLS.call("create_draft_bill", BILL)["error"]
    zoho.fail_post = False
    assert tools.TOOLS.call("create_draft_bill", BILL)["bill_id"] == "B1"


def test_bill_creation_off_by_default(zoho, monkeypatch):
    monkeypatch.delenv("ZOHO_ALLOW_BILL_CREATION")
    assert "switched off" in tools.TOOLS.call("create_draft_bill", BILL)["error"]
    assert not zoho.posted
