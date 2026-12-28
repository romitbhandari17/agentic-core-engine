from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    # A typo in a manifest must fail loudly, never silently drop a guardrail.
    model_config = ConfigDict(extra="forbid", protected_namespaces=())


# Which models a pack uses, and its step limit.
class ModelConfig(Strict):
    primary_model_id: str
    extraction_model_id: str
    temperature: float = Field(0.0, ge=0, le=1)
    max_tokens: int = 4096
    max_iterations: int = Field(12, ge=1, le=50)


# Which documents the agent may search.
class RagConfig(Strict):
    knowledge_base_id_env: str
    domain_filter: str = Field(min_length=1)
    top_k: int = Field(5, ge=1, le=50)
    search_type: Literal["HYBRID", "SEMANTIC"] = "HYBRID"


# A connector and the tools this pack may call on it.
class McpServerRef(Strict):
    name: str
    allowed_tools: list[str]


class AutoApproveRules(Strict):
    """A gated tool skips approval only if a trusted tool result backs its arguments."""

    tools: list[str]
    evidence_tool: str
    bind_fields: list[str] = Field(min_length=1)
    require_true: list[str] = Field(default_factory=list)
    max_amount: float
    max_price_variance_pct: float
    amount_field: str = "total_amount"
    variance_field: str = "max_price_variance_pct"


# Which tools need a person, and when that may be skipped.
class Guardrails(Strict):
    bedrock_guardrail_id_env: str | None = None
    require_human_approval_for_tools: list[str]
    auto_approve_rules: AutoApproveRules | None = None


# Where approval cards are sent.
class HitlChannel(Strict):
    type: Literal["slack", "teams", "ui"]  # ui: nothing is sent; approvers use the dashboard
    destination_env: str = ""


# Schema of manifest.yaml: everything that makes one agent different from another.
class UseCaseManifest(Strict):
    use_case_id: str
    version: str
    description: str
    model: ModelConfig
    rag: RagConfig
    mcp_servers: list[McpServerRef]
    guardrails: Guardrails
    hitl_channel: HitlChannel
    system_prompt: str = "prompts/system.md"
    extraction_prompt: str | None = None
    workflow: str | None = None  # rule-based steps; the model is the fallback
