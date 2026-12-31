"""Helpdesk tools. No helpdesk is connected: replies and handovers are only recorded."""

import hashlib
from typing import Any

from pydantic import Field

from mcp_servers.common.base_mcp import Tool, ToolInput, ToolSet
from mcp_servers.common.idempotency import once
from mcp_servers.order_system.tools import find_order

class TicketInput(ToolInput):
    customer_email: str = Field(min_length=3, description="Set by the platform")
    ticket_id: str = Field(min_length=1, description="Set by the platform")


class StatusInput(TicketInput):
    order_id: str


class ReplyInput(TicketInput):
    body: str = Field(min_length=1)


class EscalateInput(TicketInput):
    reason: str = Field(min_length=1)


def _record(request: TicketInput, kind: str, text: str) -> dict[str, Any]:
    digest = hashlib.sha256(text.encode()).hexdigest()[:16]
    stored, created = once(f"{kind}#{request.tenant_id}#{request.ticket_id}#{digest}",
                           {"ticket_id": request.ticket_id, kind: text, "status": "recorded (sample data, not sent)"})
    return {**stored, "duplicate": not created}


def send_status_reply(request: StatusInput) -> dict[str, Any]:
    """The text comes from order data only, so it is safe to send without approval."""
    order = find_order(request.order_id, request.customer_email)
    if order is None:
        return {"error": "no such order for this customer"}
    text = f"Your order {order['order_id']} ({order['item']}) is {order['status']}."
    if order.get("tracking"):
        text += f" Tracking number: {order['tracking']}."
    return _record(request, "reply", text)


def send_reply(request: ReplyInput) -> dict[str, Any]:
    return _record(request, "reply", request.body)


def escalate_ticket(request: EscalateInput) -> dict[str, Any]:
    return _record(request, "escalation", request.reason)


TOOLS = ToolSet("helpdesk", [
    Tool("send_status_reply", "Reply with the order status. The platform writes the text.", StatusInput,
         send_status_reply),
    Tool("send_reply", "Reply to the customer in your own words.", ReplyInput, send_reply),
    Tool("escalate_ticket", "Hand the ticket to a person.", EscalateInput, escalate_ticket),
])
