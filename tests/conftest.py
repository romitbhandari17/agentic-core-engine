from typing import Any

import pytest

from core.engine.audit_logger import AuditLogger
from core.engine.hitl_manager import HitlManager
from core.engine.mcp_registry import LocalRegistry
from core.engine.memory import InMemoryMemory
from core.engine.orchestrator import Orchestrator
from core.engine.rag_client import RagClient
from core.engine.stores import InMemoryStore
from mcp_servers.common import idempotency


def tool_use(name: str, arguments: dict[str, Any], use_id: str = "t1") -> dict[str, Any]:
    content = [{"toolUse": {"toolUseId": use_id, "name": name, "input": arguments}}]
    return {"stopReason": "tool_use", "output": {"message": {"role": "assistant", "content": content}}}


def say(text: str) -> dict[str, Any]:
    return {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": [{"text": text}]}}}


class FakeBedrock:
    def __init__(self) -> None:
        self.script: list[dict[str, Any]] = []
        self.requests: list[dict[str, Any]] = []

    def converse(self, **request: Any) -> dict[str, Any]:
        self.requests.append({**request, "messages": list(request["messages"])})
        return self.script.pop(0)


class FakeKb:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.results: list[dict[str, Any]] = []

    def retrieve(self, **request: Any) -> dict[str, Any]:
        self.requests.append(request)
        return {"retrievalResults": self.results}


class Harness:
    def __init__(self) -> None:
        self.bedrock, self.kb = FakeBedrock(), FakeKb()
        self.cards: list[Any] = []
        self.approvals = InMemoryStore()
        self.audit = AuditLogger()
        self.engine = Orchestrator(
            bedrock=self.bedrock, rag=RagClient(self.kb),
            registry=LocalRegistry(["erp_zoho", "email_comms", "voice_outbound"]),
            hitl=HitlManager(self.approvals, lambda card, *_: self.cards.append(card)),
            audit=self.audit, memory=InMemoryMemory(), idempotency=InMemoryStore(),
            attachment_loader=lambda uri: b"invoice", attachment_bucket="docs",
        )


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEDROCK_KB_ID", "kb-test")
    for name in ("IDEMPOTENCY_TABLE", "MOCK_ERP", "PRIMARY_MODEL_ID", "EXTRACTION_MODEL_ID", "BEDROCK_GUARDRAIL_ID"):
        monkeypatch.delenv(name, raising=False)
    idempotency.reset()


@pytest.fixture
def harness() -> Harness:
    return Harness()
