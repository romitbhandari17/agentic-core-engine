"""Accounts-payable tools. MOCK_ERP=true (default) serves fixtures."""

import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from mcp_servers.common.base_mcp import Tool, ToolInput, ToolSet
from mcp_servers.common.idempotency import once

FIXTURES = json.loads((Path(__file__).parent / "fixtures.json").read_text())
TOLERANCE = 1.0  # rounding, in invoice currency


def _data() -> dict[str, Any]:
    if os.getenv("MOCK_ERP", "true").lower() != "true":
        raise ValueError("live Zoho access is not implemented yet; set MOCK_ERP=true")
    return FIXTURES


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str
    quantity: float = Field(gt=0)
    unit_price: float = Field(ge=0)


class Price(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str
    unit_price: float = Field(gt=0)


class PoInput(ToolInput):
    po_number: str


class VendorInput(ToolInput):
    vendor_id: str


class BillInput(ToolInput):
    invoice_number: str = Field(min_length=1)
    po_number: str
    lines: list[Line] = Field(min_length=1)
    freight: float = Field(0, ge=0)
    tax_amount: float = Field(0, ge=0)
    total_amount: float = Field(gt=0)


class MatchInput(BillInput):
    vendor_gstin: str
    contracted_prices: list[Price] = Field(default_factory=list, description="Unit prices from the vendor rate card")


def get_purchase_order(request: PoInput) -> dict[str, Any]:
    po = _data()["purchase_orders"].get(request.po_number)
    return po or {"error": f"purchase order {request.po_number} not found"}


def get_goods_receipt(request: PoInput) -> dict[str, Any]:
    receipts = _data()["goods_receipts"].get(request.po_number, [])
    return {"po_number": request.po_number, "receipts": receipts}


def get_vendor(request: VendorInput) -> dict[str, Any]:
    return _data()["vendors"].get(request.vendor_id) or {"error": "vendor not found"}


def match_invoice(request: MatchInput) -> dict[str, Any]:
    """Deterministic 3-way match, so the arithmetic never depends on the model."""
    data = _data()
    po = data["purchase_orders"].get(request.po_number)
    if not po:
        return {"error": f"purchase order {request.po_number} not found"}
    issues: list[dict[str, Any]] = []
    max_variance = 0.0

    if data["vendors"][po["vendor_id"]]["gstin"] != request.vendor_gstin:
        issues.append({"type": "vendor_mismatch"})
    ordered = {line["sku"]: line for line in po["lines"]}
    received: dict[str, float] = defaultdict(float)
    for receipt in data["goods_receipts"].get(request.po_number, []):
        for line in receipt["lines"]:
            received[line["sku"]] += line["quantity"]
    contracted = {p.sku: p.unit_price for p in request.contracted_prices}
    billed: dict[str, float] = defaultdict(float)

    for line in request.lines:
        billed[line.sku] += line.quantity
        if line.sku not in ordered:
            issues.append({"type": "not_on_po", "sku": line.sku})
            continue
        references = [("po", ordered[line.sku]["unit_price"])]
        if line.sku in contracted:
            references.append(("rate_card", contracted[line.sku]))
        for source, expected in references:
            variance = round((line.unit_price - expected) / expected * 100, 4)
            max_variance = max(max_variance, abs(variance))
            if variance > 0:
                issues.append({"type": "price_variance", "sku": line.sku, "against": source,
                               "expected": expected, "billed": line.unit_price, "variance_pct": variance})
    for sku, quantity in billed.items():
        if sku not in ordered:
            continue
        if quantity > ordered[sku]["quantity"]:
            issues.append({"type": "over_ordered_quantity", "sku": sku, "ordered": ordered[sku]["quantity"], "billed": quantity})
        if quantity > received[sku]:
            issues.append({"type": "short_receipt", "sku": sku, "received": received[sku], "billed": quantity})

    subtotal = sum(line.quantity * line.unit_price for line in request.lines)
    if request.freight > po["freight"] + TOLERANCE:
        issues.append({"type": "freight_over_po", "expected": po["freight"], "billed": request.freight})
    expected_tax = round(subtotal * po["tax_rate_pct"] / 100, 2)
    if abs(request.tax_amount - expected_tax) > TOLERANCE:
        issues.append({"type": "tax_mismatch", "expected": expected_tax, "billed": request.tax_amount})
    expected_total = round(subtotal + request.freight + request.tax_amount, 2)
    if abs(request.total_amount - expected_total) > TOLERANCE:
        issues.append({"type": "total_mismatch", "expected": expected_total, "billed": request.total_amount})

    # Echo the matched values so the engine can bind a later bill to this result.
    return {
        **request.model_dump(include={"invoice_number", "po_number", "freight", "tax_amount", "total_amount"}),
        "lines": [line.model_dump() for line in request.lines],
        "vendor_id": po["vendor_id"],
        # Price rises within 1% are reported but still count as a match.
        "clean_match": not [i for i in issues if not (i["type"] == "price_variance" and i["variance_pct"] <= 1.0)],
        "max_price_variance_pct": max_variance,
        "discrepancies": issues,
    }


def create_draft_bill(request: BillInput) -> dict[str, Any]:
    po = _data()["purchase_orders"].get(request.po_number)
    if not po:
        return {"error": f"purchase order {request.po_number} not found"}
    vendor_id = po["vendor_id"]  # from the ERP, never from the model
    key = f"bill#{request.tenant_id}#{vendor_id}#{request.invoice_number.strip().upper()}"
    bill = {
        **request.model_dump(exclude={"tenant_id"}),
        "bill_id": f"BILL-{vendor_id}-{request.invoice_number}", "vendor_id": vendor_id, "status": "draft",
    }
    stored, created = once(key, bill)
    return {**stored, "duplicate": not created}


TOOLS = ToolSet("erp_zoho", [
    Tool("get_purchase_order", "Fetch a purchase order with its lines and terms.", PoInput, get_purchase_order),
    Tool("get_goods_receipt", "Fetch goods receipt notes (GRN) for a purchase order.", PoInput, get_goods_receipt),
    Tool("get_vendor", "Fetch vendor master data.", VendorInput, get_vendor),
    Tool("match_invoice", "3-way match an invoice against its PO, GRNs and rate card prices.", MatchInput, match_invoice),
    Tool("create_draft_bill", "Create a draft vendor bill in the ERP.", BillInput, create_draft_bill),
])
