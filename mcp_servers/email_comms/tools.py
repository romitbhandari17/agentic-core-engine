"""Vendor communication tools. Drafting and sending are separate, both gated."""

import hashlib
import os
from typing import Any

from pydantic import Field

from mcp_servers.common.base_mcp import Tool, ToolInput, ToolSet
from mcp_servers.common.idempotency import once


class DraftInput(ToolInput):
    invoice_number: str
    vendor_email: str
    subject: str = Field(max_length=200)
    body: str = Field(max_length=10_000)


class SendInput(ToolInput):
    draft_id: str


# Saves a draft; nothing is sent.
def draft_vendor_dispute_email(request: DraftInput) -> dict[str, Any]:
    digest = hashlib.sha256(f"{request.tenant_id}|{request.invoice_number}|{request.body}".encode()).hexdigest()[:16]
    draft = {**request.model_dump(exclude={"tenant_id"}), "draft_id": f"DRAFT-{digest}", "status": "drafted"}
    stored, _ = once(f"draft#{request.tenant_id}#DRAFT-{digest}", draft)
    return stored


# Mock send. The AP pack does not allow the agent to call this.
def send_approved_email(request: SendInput) -> dict[str, Any]:
    if os.getenv("MOCK_EMAIL", "true").lower() != "true":
        raise ValueError("live email sending is not implemented yet; set MOCK_EMAIL=true")
    _, created = once(f"sent#{request.tenant_id}#{request.draft_id}", {"draft_id": request.draft_id})
    return {"draft_id": request.draft_id, "status": "sent (mock)", "duplicate": not created}


TOOLS = ToolSet("email_comms", [
    Tool("draft_vendor_dispute_email", "Draft a dispute email to a vendor. Does not send.", DraftInput,
         draft_vendor_dispute_email),
    Tool("send_approved_email", "Send an approved draft.", SendInput, send_approved_email),
])
