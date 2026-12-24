from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Identifiers end up in S3 prefixes, DynamoDB keys and retrieval filters.
IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"


class UniversalInboundEvent(BaseModel):
    """Every channel normalizes into this before reaching the orchestrator."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=256)
    tenant_id: str = Field(pattern=IDENTIFIER)
    use_case_id: str = Field(pattern=IDENTIFIER)
    channel: Literal["email", "slack", "teams", "whatsapp", "voice", "webhook"]
    session_id: str = Field(min_length=1, max_length=100)
    actor_id: str
    text_content: str
    attachments: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
