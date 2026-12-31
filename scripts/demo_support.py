"""Run two sample tickets through the real engine and tools, offline.

The model's choices are scripted here, so this shows the tools and the approval step, not model quality.

    python -m scripts.demo_support
"""

import json
import logging
import os
from pathlib import Path
from typing import Any

import structlog

from core.engine.audit_logger import AuditLogger
from core.engine.hitl_manager import HitlManager
from core.engine.mcp_registry import LocalRegistry
from core.engine.memory import InMemoryMemory
from core.engine.orchestrator import Orchestrator
from core.engine.rag_client import RagClient
from core.engine.stores import InMemoryStore
from core.schemas.event import UniversalInboundEvent
from scripts.process_support_inbox import ticket_event


def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    content = [{"toolUse": {"toolUseId": name, "name": name, "input": arguments}}]
    return {"stopReason": "tool_use", "output": {"message": {"role": "assistant", "content": content}}}


def say(text: str) -> dict[str, Any]:
    return {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": [{"text": text}]}}}


class Scripted:
    def __init__(self, steps: list[dict[str, Any]]) -> None:
        self.steps = steps

    def converse(self, **request: Any) -> dict[str, Any]:
        return self.steps.pop(0)


class NoKnowledgeBase:
    def retrieve(self, **request: Any) -> dict[str, Any]:
        return {"retrievalResults": []}


SAMPLES = Path(__file__).resolve().parents[1] / "packs" / "customer_support" / "sample_tickets"
SCRIPT = [
    # T-3002: order status, answered without approval
    call("send_status_reply", {"order_id": "SO-5513"}),
    say("Sent the order status."),
    # T-3001: damaged item, refund needs a person
    call("check_refund_eligibility", {"order_id": "SO-5512"}),
    call("create_refund", {"order_id": "SO-5512", "amount": 2499, "reason": "arrived damaged"}),
    say("The refund request is finished."),
]


def main() -> None:
    os.environ.setdefault("BEDROCK_KB_ID", "local")
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))  # hide audit logs
    audit = AuditLogger()
    engine = Orchestrator(
        bedrock=Scripted(list(SCRIPT)), rag=RagClient(NoKnowledgeBase()),
        registry=LocalRegistry(["helpdesk", "order_system"]),
        hitl=HitlManager(InMemoryStore(), lambda *_: None), audit=audit, memory=InMemoryMemory(),
        idempotency=InMemoryStore(), attachment_loader=lambda uri: b"", attachment_bucket="local",
    )
    for ticket in ("T-3002", "T-3001"):
        event = ticket_event(SAMPLES / f"{ticket}.txt", "demo")
        result = engine.handle_event(UniversalInboundEvent(**event))
        print(f"\n{ticket}: {result.status}\n{result.text}")
        if result.status == "pending_approval":
            approve = input("Approve the refund? [y/N] ").strip().lower() == "y"
            done = engine.resume(approval_id=result.approval_id, tenant_id="demo", approve=approve,
                                 approver_id="local-user")
            print(f"{ticket}: {done.status}")
    print("\nTool calls:")
    for record in audit.records:
        if record["kind"] == "tool_call":
            detail = json.loads(record["detail"]) if isinstance(record["detail"], str) else record["detail"]
            print(f"  {detail['tool']}: {json.dumps(detail['output'])}")


if __name__ == "__main__":
    main()
