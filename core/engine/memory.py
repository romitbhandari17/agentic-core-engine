"""Short-term conversation memory (AgentCore Memory), namespaced by tenant."""

from datetime import datetime, timezone
from typing import Any, Protocol


# Interface for conversation memory.
class Memory(Protocol):
    def load(self, tenant_id: str, session_id: str) -> list[tuple[str, str]]: ...
    def append(self, tenant_id: str, session_id: str, turns: list[tuple[str, str]]) -> None: ...


# For tests and local runs.
class InMemoryMemory:
    def __init__(self) -> None:
        self._turns: dict[tuple[str, str], list[tuple[str, str]]] = {}

    def load(self, tenant_id: str, session_id: str) -> list[tuple[str, str]]:
        return list(self._turns.get((tenant_id, session_id), []))

    def append(self, tenant_id: str, session_id: str, turns: list[tuple[str, str]]) -> None:
        self._turns.setdefault((tenant_id, session_id), []).extend(turns)


# AWS implementation; actorId is the tenant, so sessions never cross tenants.
class AgentCoreMemory:
    def __init__(self, client: Any, memory_id: str) -> None:
        self._client = client  # boto3 "bedrock-agentcore"
        self._memory_id = memory_id

    def load(self, tenant_id: str, session_id: str) -> list[tuple[str, str]]:
        events = self._client.list_events(
            memoryId=self._memory_id,
            actorId=tenant_id,
            sessionId=session_id,
            includePayloads=True,
            maxResults=20,
        ).get("events", [])
        turns = []
        for event in sorted(events, key=lambda e: e["eventTimestamp"]):
            for part in event.get("payload", []):
                message = part.get("conversational")
                if message:
                    turns.append((message["role"].lower(), message["content"]["text"]))
        return turns

    def append(self, tenant_id: str, session_id: str, turns: list[tuple[str, str]]) -> None:
        payload = [
            {"conversational": {"role": role.upper(), "content": {"text": text[:9000]}}}
            for role, text in turns
            if text
        ]
        if payload:
            self._client.create_event(
                memoryId=self._memory_id,
                actorId=tenant_id,
                sessionId=session_id,
                eventTimestamp=datetime.now(timezone.utc),
                payload=payload,
            )
