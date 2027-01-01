"""Vendor communication tools.

With EMAIL_FROM set, an approved dispute email is sent through SES; otherwise it is only saved as a
draft. The AP pack lists the tool under require_human_approval_for_tools, so a person reads it first.
"""

import hashlib
import os
from typing import Any

from pydantic import Field

from mcp_servers.common.base_mcp import Tool, ToolInput, ToolSet
from mcp_servers.common.idempotency import once, release, save


class DraftInput(ToolInput):
    invoice_number: str
    vendor_email: str
    subject: str = Field(max_length=200)
    body: str = Field(max_length=10_000)


class SendInput(ToolInput):
    draft_id: str


def _ses_send(sender: str, to: str, subject: str, body: str) -> str:
    import boto3

    reply_to = os.getenv("EMAIL_REPLY_TO")
    return boto3.client("ses").send_email(
        Source=sender, Destination={"ToAddresses": [to]}, ReplyToAddresses=[reply_to] if reply_to else [],
        Message={"Subject": {"Data": subject}, "Body": {"Text": {"Data": body}}},
    )["MessageId"]


# Send once. A refusal by SES frees the claim for a retry; an unclear failure keeps it, so nothing goes twice.
def _send(draft: dict[str, Any], tenant_id: str, sender: str) -> dict[str, Any]:
    key = f"sent#{tenant_id}#{draft['draft_id']}"
    # A test recipient takes every email, so real vendors receive nothing while testing.
    to = os.getenv("EMAIL_TEST_RECIPIENT") or draft["vendor_email"]
    stored, created = once(key, {**draft, "status": "sending", "sent_to": to})
    if not created:
        return {**stored, "duplicate": True}
    try:
        message_id = _ses_send(sender, to, draft["subject"], draft["body"])
    except Exception as error:
        if hasattr(error, "response"):  # botocore ClientError: SES did not accept it
            release(key)
        raise ValueError(f"the email was not sent: {error}") from error
    sent = {**draft, "status": "sent", "sent_to": to, "message_id": message_id}
    save(key, sent)
    return sent


def draft_vendor_dispute_email(request: DraftInput) -> dict[str, Any]:
    digest = hashlib.sha256(f"{request.tenant_id}|{request.invoice_number}|{request.body}".encode()).hexdigest()[:16]
    draft = {**request.model_dump(exclude={"tenant_id"}), "draft_id": f"DRAFT-{digest}", "status": "drafted"}
    stored, _ = once(f"draft#{request.tenant_id}#DRAFT-{digest}", draft)
    sender = os.getenv("EMAIL_FROM")
    return _send(stored, request.tenant_id, sender) if sender else stored


# Mock send. The AP pack does not allow the agent to call this.
def send_approved_email(request: SendInput) -> dict[str, Any]:
    if os.getenv("MOCK_EMAIL", "true").lower() != "true":
        raise ValueError("live email sending is not implemented yet; set MOCK_EMAIL=true")
    _, created = once(f"sent#{request.tenant_id}#{request.draft_id}", {"draft_id": request.draft_id})
    return {"draft_id": request.draft_id, "status": "sent (mock)", "duplicate": not created}


TOOLS = ToolSet("email_comms", [
    Tool("draft_vendor_dispute_email", "Email a vendor about a disputed invoice, once a person approves. Saved as a draft if sending is off.", DraftInput,
         draft_vendor_dispute_email),
    Tool("send_approved_email", "Send an approved draft.", SendInput, send_approved_email),
])
