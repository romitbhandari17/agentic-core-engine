from datetime import datetime
from typing import Any

from pydantic import BaseModel


class PendingToolCall(BaseModel):
    tool_use_id: str
    tool_name: str
    server_name: str
    arguments: dict[str, Any]


class UniversalApprovalCard(BaseModel):
    approval_id: str
    tenant_id: str
    use_case_id: str
    session_id: str
    requested_by: str
    summary: str
    actions: list[PendingToolCall]
    citations: list[str] = []
    expires_at: datetime
