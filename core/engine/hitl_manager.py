"""Pause on gated tool calls, persist the run, and resume exactly once."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from core.engine.errors import ApprovalError, SecurityError
from core.engine.stores import Store
from core.schemas.approval import PendingToolCall, UniversalApprovalCard
from core.schemas.manifest import AutoApproveRules

Notifier = Callable[[UniversalApprovalCard, str, str], None]  # card, channel type, destination env
MAX_STATE_BYTES = 350_000  # DynamoDB items are capped at 400 KB


def is_auto_approved(
    rules: AutoApproveRules | None,
    tool_name: str,
    arguments: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> bool:
    """True only when the latest matching evidence result backs every bound argument."""
    if rules is None or tool_name not in rules.tools:
        return False
    for result in reversed(evidence):
        if any(field not in result or result[field] != arguments.get(field) for field in rules.bind_fields):
            continue
        amount = result.get(rules.amount_field)
        variance = result.get(rules.variance_field)
        if not isinstance(amount, (int, float)) or not isinstance(variance, (int, float)):
            return False
        return (
            all(result.get(flag) is True for flag in rules.require_true)
            and 0 <= amount <= rules.max_amount
            and abs(variance) <= rules.max_price_variance_pct
        )
    return False


# Human-in-the-loop: save the paused run, notify, let exactly one decision win.
class HitlManager:
    def __init__(self, store: Store, notifier: Notifier, ttl_hours: int = 72) -> None:
        self._store = store
        self._notifier = notifier
        self._ttl = timedelta(hours=ttl_hours)

    # Store the run as PENDING and send the approval card.
    def pause(
        self,
        *,
        tenant_id: str,
        use_case_id: str,
        session_id: str,
        actor_id: str,
        summary: str,
        actions: list[PendingToolCall],
        citations: list[str],
        state: dict[str, Any],
        channel_type: str,
        destination_env: str,
    ) -> UniversalApprovalCard:
        card = UniversalApprovalCard(
            approval_id=uuid.uuid4().hex,
            tenant_id=tenant_id,
            use_case_id=use_case_id,
            session_id=session_id,
            requested_by=actor_id,
            summary=summary,
            actions=actions,
            citations=citations,
            expires_at=datetime.now(timezone.utc) + self._ttl,
        )
        serialized = json.dumps(state)
        if len(serialized.encode()) > MAX_STATE_BYTES:
            raise ValueError("conversation state is too large to suspend")
        self._store.create(
            card.approval_id,
            {
                "tenant_id": tenant_id,
                "status": "PENDING",
                "state": serialized,
                "card": card.model_dump_json(),
                "expires_at": int(card.expires_at.timestamp()),
            },
        )
        self._notifier(card, channel_type, destination_env)
        return card

    # Take ownership of a pending approval (checks tenant, status and expiry).
    def claim(
        self, *, approval_id: str, tenant_id: str, approve: bool, approver_id: str
    ) -> tuple[UniversalApprovalCard, dict[str, Any]]:
        item = self._store.get(approval_id)
        if not item:
            raise ApprovalError("unknown approval")
        if item["tenant_id"] != tenant_id:
            raise SecurityError("approval belongs to another tenant")
        status = "EXECUTING" if approve else "REJECTED"
        # The conditional write is the idempotency guard: only one callback wins.
        if not self._store.transition(approval_id, "PENDING", {"status": status, "approver_id": approver_id}):
            raise ApprovalError("approval already decided or expired")
        return UniversalApprovalCard.model_validate_json(item["card"]), json.loads(item["state"])

    # Record how an approved run ended.
    def finish(self, approval_id: str, status: str) -> None:
        item = self._store.get(approval_id)
        if item and item["status"] == "EXECUTING":
            self._store.transition(approval_id, "EXECUTING", {"status": status})
