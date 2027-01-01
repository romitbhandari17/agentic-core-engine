"""Rule-based AP reconciliation. The model is only the fallback.

`parse_document` reads an invoice without a model. `next_step` proposes the next tool call in the same
shape as a Bedrock Converse response, so approvals, audit and tenant rules apply unchanged. Both return
None when the rules are not sure, and the engine then asks the model.
"""

import json
import re
from typing import Any

PREFIX = "wf-"  # marks tool calls made by rules, so we can tell when the model has taken over
ROUNDING = 1.0
NUMBER = r"([\d,]+(?:\.\d+)?)"
ATTACHMENT = re.compile(r"<attachment source=[^\n]*>\n(.*?)\n</attachment>", re.S)


def _num(value: str) -> float:
    return float(value.replace(",", ""))


def parse_document(text: str) -> str | None:
    """Strict: accept only when every field is found once and the arithmetic adds up."""

    def only(pattern: str) -> str | None:
        found = set(re.findall(pattern, text, re.M | re.I))
        return found.pop() if len(found) == 1 else None

    gstin = only(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z]\dZ[A-Z0-9])\b")
    number = only(r"Invoice\s*(?:No|Number)\s*[.:#]\s*([\w/-]+)")
    po = only(r"\bPO\s*(?:No|Number)?\s*[.:#]\s*([\w/-]+)")
    total = only(rf"^\s*(?:GRAND\s+)?TOTAL\s*(?:INR)?\s*[:]?\s*{NUMBER}\s*$")
    freight = only(rf"^\s*Freight\s*[:]?\s*{NUMBER}\s*$")
    rows = re.findall(rf"^\s*([A-Z0-9][A-Z0-9-]+)\s+.+?\s+Qty\s+{NUMBER}\s+Rate\s+{NUMBER}\s+Amount\s+{NUMBER}\s*$",
                      text, re.M)
    if not (gstin and number and po and total and rows) or len(rows) != len(re.findall(r"\bQty\b", text)):
        return None
    if re.search(r"Freight", text, re.I) and freight is None:
        return None
    tax = sum(_num(v) for v in re.findall(rf"^\s*(?:IGST|CGST|SGST)\s*[\d.]+%\s+{NUMBER}\s*$", text, re.M))
    lines = [{"sku": sku, "quantity": _num(q), "unit_price": _num(p)} for sku, q, p, _ in rows]
    if any(abs(_num(q) * _num(p) - _num(a)) > ROUNDING for _, q, p, a in rows):
        return None
    expected = sum(_num(a) for *_, a in rows) + _num(freight or "0") + tax
    if abs(expected - _num(total)) > ROUNDING:
        return None
    return json.dumps({"vendor_gstin": gstin, "invoice_number": number, "po_number": po, "lines": lines,
                       "freight": _num(freight or "0"), "tax_amount": round(tax, 2), "total_amount": _num(total)})


# Validate extracted JSON; None if anything needed is missing.
def _invoice(extracted: str) -> dict[str, Any] | None:
    try:
        data = json.loads(re.sub(r"^```(?:json)?|```$", "", extracted.strip()).strip())
        invoice = {
            "invoice_number": str(data["invoice_number"] or ""),
            "po_number": str(data["po_number"] or ""),
            "lines": [{"sku": str(line["sku"] or ""), "quantity": float(line["quantity"]),
                       "unit_price": float(line["unit_price"])} for line in data["lines"]],
            "freight": float(data.get("freight") or 0),
            "tax_amount": float(data.get("tax_amount") or 0),
            "total_amount": float(data["total_amount"]),
            "vendor_gstin": str(data["vendor_gstin"] or ""),
        }
    except (ValueError, KeyError, TypeError):
        return None
    complete = all(invoice[k] for k in ("invoice_number", "po_number", "vendor_gstin", "lines"))
    return invoice if complete and all(line["sku"] for line in invoice["lines"]) else None


def _rate_card(hits: list[dict[str, Any]], vendor: dict[str, Any], skus: set[str]) -> list[dict[str, Any]] | None:
    """Prices from this vendor's rate card. None means a card mentions a SKU but we cannot read it safely."""
    prices: dict[str, set[float]] = {}
    for hit in hits:
        text = hit.get("text", "")
        if vendor["gstin"] not in text and vendor["name"] not in text:
            continue
        for sku in skus:
            for value in re.findall(rf"^\|\s*{re.escape(sku)}\s*\|[^|\n]*\|\s*{NUMBER}\s*\|", text, re.M):
                prices.setdefault(sku, set()).add(_num(value))
    mentioned = {sku for sku in skus for hit in hits if sku in hit.get("text", "")}
    if mentioned - prices.keys() or any(len(v) != 1 for v in prices.values()):
        return None
    return [{"sku": sku, "unit_price": values.pop()} for sku, values in sorted(prices.items())]


def _call(name: str, arguments: dict[str, Any], note: str = "") -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"text": note}] if note else []
    content.append({"toolUse": {"toolUseId": PREFIX + name, "name": name, "input": arguments}})
    return {"stopReason": "tool_use", "output": {"message": {"role": "assistant", "content": content}}}


def _say(text: str) -> dict[str, Any]:
    return {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": [{"text": text}]}}}


# Decide the next tool call by rules; None hands over to the model.
def next_step(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    # The current turn starts at the last user message that carries text rather than tool results.
    start = next((i for i in range(len(messages) - 1, -1, -1)
                  if messages[i]["role"] == "user" and any("text" in p for p in messages[i]["content"])), None)
    if start is None:
        return None
    documents = ATTACHMENT.findall([p["text"] for p in messages[start]["content"] if "text" in p][-1])
    invoice = _invoice(documents[0]) if len(documents) == 1 else None
    if invoice is None:
        return None

    done: dict[str, dict[str, Any]] = {}
    for message in messages[start + 1:]:
        for part in message["content"]:
            if "toolUse" in part and not part["toolUse"]["toolUseId"].startswith(PREFIX):
                return None  # the model took over; let it finish
            if "toolResult" in part:
                result = part["toolResult"]
                done[result["toolUseId"].removeprefix(PREFIX)] = json.loads(result["content"][0]["text"])

    number, po_number = invoice["invoice_number"], invoice["po_number"]
    for output in done.values():
        if "Rejected by approver" in str(output.get("error", "")):
            return _say(f"Invoice {number}: the proposed action was rejected. Nothing was done.")
        if "error" in output:
            return None

    if "get_purchase_order" not in done:
        return _call("get_purchase_order", {"po_number": po_number})
    po = done["get_purchase_order"]
    if "get_goods_receipt" not in done:
        return _call("get_goods_receipt", {"po_number": po_number})
    skus = {line["sku"] for line in invoice["lines"]}
    if skus - {line["sku"] for line in po["lines"]}:
        return None  # mapping vendor codes to PO SKUs needs judgement
    if "get_vendor" not in done:
        return _call("get_vendor", {"vendor_id": po["vendor_id"]})
    vendor = done["get_vendor"]
    if "search_knowledge_base" not in done:
        return _call("search_knowledge_base", {"query": f"rate card {vendor['name']}"})
    prices = _rate_card(done["search_knowledge_base"]["results"], vendor, skus)
    if prices is None:
        return None
    if "match_invoice" not in done:
        return _call("match_invoice", {**invoice, "contracted_prices": prices})
    match = done["match_invoice"]
    checked = "purchase order, goods receipt" + (" and rate card" if prices else "; no rate card price was found")

    if match["clean_match"]:
        if "create_draft_bill" not in done:
            bill = {k: v for k, v in invoice.items() if k != "vendor_gstin"}
            return _call("create_draft_bill", bill,
                         f"Invoice {number} ({invoice['total_amount']:,.2f}) from {vendor['name']} matches the "
                         f"{checked}. I propose a draft bill.")
        return _say(f"Invoice {number} matched the {checked}. Draft bill {done['create_draft_bill']['bill_id']}.")

    issues = [" ".join(f"{k}={v}" for k, v in issue.items() if k != "type").join((f"- {issue['type']}: ", ""))
              for issue in match["discrepancies"]]
    listing = "\n".join(issues)
    if any(issue["type"] == "vendor_mismatch" for issue in match["discrepancies"]):
        return _say(f"Invoice {number}: the GSTIN does not match the vendor on {po_number}. "
                    f"No bill or email was created. Please review manually.\n{listing}")
    if "draft_vendor_dispute_email" not in done:
        body = (f"Dear {vendor['name']},\n\nWe could not accept invoice {number} against {po_number} "
                f"for these reasons:\n\n{listing}\n\nPlease send a corrected invoice or a credit note.\n\n"
                "Accounts Payable")
        return _call("draft_vendor_dispute_email",
                     {"invoice_number": number, "vendor_email": vendor["email"],
                      "subject": f"Discrepancies on invoice {number}", "body": body},
                     f"Invoice {number} from {vendor['name']} does not match:\n{listing}\nI propose a dispute email.")
    email = done["draft_vendor_dispute_email"]
    result = f"sent to {email['sent_to']}" if email.get("status") == "sent" else "drafted, not sent"
    return _say(f"Invoice {number} did not match. A dispute email was {result}.\n{listing}")
