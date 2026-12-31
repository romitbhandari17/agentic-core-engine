"""Order tools on sample data. Refund and replacement rules are checked here, not by the model."""

import json
from pathlib import Path
from typing import Any

from pydantic import Field

from mcp_servers.common.base_mcp import Tool, ToolInput, ToolSet
from mcp_servers.common.idempotency import once

FIXTURES = json.loads((Path(__file__).parent / "fixtures.json").read_text())
RETURN_WINDOW_DAYS = 7


class OrderInput(ToolInput):
    customer_email: str = Field(min_length=3, description="Set by the platform")
    order_id: str


class RefundInput(OrderInput):
    amount: float = Field(gt=0)
    reason: str = Field(min_length=1)


class ReplacementInput(OrderInput):
    reason: str = Field(min_length=1)


def find_order(order_id: str, customer_email: str) -> dict[str, Any] | None:
    """Another customer's order looks the same as a missing one."""
    order = FIXTURES["orders"].get(order_id)
    if not order or order["customer_email"].lower() != customer_email.strip().lower():
        return None
    return {"order_id": order_id, **order}


def _refusal(order: dict[str, Any] | None) -> str | None:
    if order is None:
        return "no such order for this customer"
    if order["status"] != "delivered":
        return "the order has not been delivered"
    if order["delivered_days_ago"] > RETURN_WINDOW_DAYS:
        return f"delivered more than {RETURN_WINDOW_DAYS} days ago"
    return None


def get_order(request: OrderInput) -> dict[str, Any]:
    return find_order(request.order_id, request.customer_email) or {"error": "no such order for this customer"}


def check_refund_eligibility(request: OrderInput) -> dict[str, Any]:
    order = find_order(request.order_id, request.customer_email)
    reason = _refusal(order)
    if reason:
        return {"eligible": False, "reason": reason}
    return {"eligible": True, "max_amount": order["total_amount"], "currency": order["currency"]}


# One refund or one replacement per order.
def _remedy(request: OrderInput, record: dict[str, Any]) -> dict[str, Any]:
    stored, created = once(f"remedy#{request.tenant_id}#{request.order_id}", record)
    if not created and stored["kind"] != record["kind"]:
        return {"error": f"this order already has a {stored['kind']}"}
    return {**stored, "duplicate": not created}


def create_refund(request: RefundInput) -> dict[str, Any]:
    order = find_order(request.order_id, request.customer_email)
    reason = _refusal(order)
    if reason:
        return {"error": reason}
    if request.amount > order["total_amount"]:
        return {"error": "the refund is more than the order total"}
    return _remedy(request, {"kind": "refund", "refund_id": f"RF-{request.order_id}", "order_id": request.order_id,
                             "amount": request.amount, "status": "recorded (sample data, no money moved)"})


def create_replacement(request: ReplacementInput) -> dict[str, Any]:
    reason = _refusal(find_order(request.order_id, request.customer_email))
    if reason:
        return {"error": reason}
    return _remedy(request, {"kind": "replacement", "replacement_id": f"RP-{request.order_id}",
                             "order_id": request.order_id, "status": "recorded (sample data, nothing shipped)"})


TOOLS = ToolSet("order_system", [
    Tool("get_order", "Fetch this customer's order and its delivery status.", OrderInput, get_order),
    Tool("check_refund_eligibility", "Check whether an order can be refunded or replaced.", OrderInput,
         check_refund_eligibility),
    Tool("create_refund", "Raise a refund for a delivered order.", RefundInput, create_refund),
    Tool("create_replacement", "Raise a replacement order.", ReplacementInput, create_replacement),
])
