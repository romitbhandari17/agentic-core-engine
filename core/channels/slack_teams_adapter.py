"""Renders approval cards. Button callbacks are handled by callback_lambda."""

import json
import os
import urllib.request
from typing import Any

import boto3

from core.engine.audit_logger import log
from core.schemas.approval import UniversalApprovalCard

CHUNK = 2800  # Slack caps a section at 3000 characters


def _details(card: UniversalApprovalCard) -> str:
    lines = [card.summary]
    for action in card.actions:
        lines.append(f"\nAction: {action.tool_name}\n{json.dumps(action.arguments, indent=2)}")
    if card.citations:
        lines.append("\nSources: " + ", ".join(card.citations))
    return "\n".join(lines)


# Slack card with Approve and Reject buttons.
def render_slack(card: UniversalApprovalCard) -> dict[str, Any]:
    text = _details(card)
    header = f"Approval required: {card.use_case_id} ({card.tenant_id})"
    sections = [
        {"type": "section", "text": {"type": "plain_text", "text": text[i : i + CHUNK]}}
        for i in range(0, len(text), CHUNK)
    ]
    value = json.dumps({"approval_id": card.approval_id, "tenant_id": card.tenant_id})
    buttons = {
        "type": "actions",
        "elements": [
            {"type": "button", "action_id": "approve", "style": "primary", "value": value,
             "text": {"type": "plain_text", "text": "Approve"}},
            {"type": "button", "action_id": "reject", "style": "danger", "value": value,
             "text": {"type": "plain_text", "text": "Reject"}},
        ],
    }
    # Never offer buttons for content the approver cannot see in full.
    if len(sections) > 45:
        sections = sections[:45]
        buttons = {"type": "section", "text": {"type": "plain_text", "text":
                   f"Too large to show here. Review approval {card.approval_id} through the approval API."}}
    return {"text": header, "blocks": [{"type": "header", "text": {"type": "plain_text", "text": header[:150]}},
                                       *sections, buttons]}


# Teams card (notification only, no buttons).
def render_teams(card: UniversalApprovalCard) -> dict[str, Any]:
    body = [
        {"type": "TextBlock", "weight": "Bolder", "text": f"Approval required: {card.approval_id}"},
        {"type": "TextBlock", "wrap": True, "text": _details(card)},
    ]
    return {"type": "message", "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive",
        "content": {"type": "AdaptiveCard", "version": "1.4", "body": body},
    }]}


def resolve_webhook(value: str) -> str:
    """The env var holds either a URL or the ARN of a customer-owned secret."""
    if value.startswith("arn:aws:secretsmanager:"):
        secret = boto3.client("secretsmanager").get_secret_value(SecretId=value)["SecretString"]
        value = json.loads(secret)["webhook_url"]
    if not value.startswith("https://"):
        raise ValueError("webhook must be an https URL")
    return value


def send_card(card: UniversalApprovalCard, channel_type: str, destination_env: str) -> None:
    if channel_type == "ui":
        return  # the dashboard reads pending approvals from the store
    # The approval is already saved, so a delivery failure is logged, not raised.
    try:
        url = resolve_webhook(os.environ[destination_env])
        payload = render_slack(card) if channel_type == "slack" else render_teams(card)
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
        )
        urllib.request.urlopen(request, timeout=10).close()
    except Exception as error:
        log.error("approval_card_delivery_failed", approval_id=card.approval_id, error=type(error).__name__)
