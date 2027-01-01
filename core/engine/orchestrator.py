"""Generic agent loop. Everything use-case specific comes from the pack."""

import json
import os
import re
import time
from pathlib import PurePosixPath
from typing import Any, Callable, Literal

from pydantic import BaseModel

from core.engine.audit_logger import AuditLogger
from core.engine.errors import SecurityError
from core.engine.hitl_manager import HitlManager, is_auto_approved
from core.engine.manifest_loader import Pack, load_pack
from core.engine.mcp_registry import ToolRegistry, ToolSpec
from core.engine.memory import Memory
from core.engine.rag_client import RagClient
from core.engine.stores import Store
from core.schemas.approval import PendingToolCall
from core.schemas.event import UniversalInboundEvent

SEARCH_TOOL = "search_knowledge_base"
ENGINE_FIELDS = ("tenant_id", "customer_email", "ticket_id")  # set by the engine, never by the model
DOCUMENT_FORMATS = {".pdf": "pdf", ".txt": "txt", ".md": "md", ".csv": "csv", ".html": "html"}
IMAGE_FORMATS = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}


# What a caller gets back from an event or an approval decision.
class RunResult(BaseModel):
    status: Literal["completed", "pending_approval", "rejected", "duplicate"]
    text: str = ""
    approval_id: str | None = None
    citations: list[str] = []


# Runs any pack: build the prompt, call rules or model, run tools, pause for approval.
class Orchestrator:
    def __init__(
        self,
        *,
        bedrock: Any,  # boto3 "bedrock-runtime"
        rag: RagClient,
        registry: ToolRegistry,
        hitl: HitlManager,
        audit: AuditLogger,
        memory: Memory,
        idempotency: Store,
        attachment_loader: Callable[[str], bytes],
        attachment_bucket: str,
        pack_loader: Callable[[str], Pack] = load_pack,
    ) -> None:
        self._bedrock = bedrock
        self._rag = rag
        self._registry = registry
        self._hitl = hitl
        self._audit = audit
        self._memory = memory
        self._idempotency = idempotency
        self._load_attachment = attachment_loader
        self._bucket = attachment_bucket
        self._load_pack = pack_loader

    # ---- entry points -------------------------------------------------

    # New inbound event. Claimed by event_id first, so a repeat is not processed twice.
    def handle_event(self, event: UniversalInboundEvent) -> RunResult:
        if not event.tenant_id:
            raise SecurityError("tenant_id is required")
        key = f"event#{event.tenant_id}#{event.event_id}"
        claim = {"status": "PROCESSING", "expires_at": int(time.time()) + 7 * 86400}
        if not self._idempotency.create(key, claim):
            stored = (self._idempotency.get(key) or {}).get("result")
            previous = RunResult.model_validate_json(stored) if stored else None
            return previous or RunResult(status="duplicate", text="event is already being processed")
        try:
            result = self._process(event)
        except Exception:
            self._idempotency.delete(key)  # allow a retry
            raise
        self._idempotency.transition(key, "PROCESSING", {"status": "DONE", "result": result.model_dump_json()})
        return result

    # Continue a paused run after a person approves or rejects.
    def resume(self, *, approval_id: str, tenant_id: str, approve: bool, approver_id: str) -> RunResult:
        card, state = self._hitl.claim(
            approval_id=approval_id, tenant_id=tenant_id, approve=approve, approver_id=approver_id
        )
        self._audit.record(
            tenant_id=tenant_id,
            session_id=card.session_id,
            kind="approval_decision",
            approval_id=approval_id,
            approve=approve,
            approver_id=approver_id,
        )
        pack = self._load_pack(card.use_case_id)
        try:
            results = state["results"]
            for call in card.actions:
                if approve:
                    output = self._invoke_tool(tenant_id, card.session_id, call)
                else:
                    output = {"error": f"Rejected by approver {approver_id}. Do not retry this action."}
                results.append(self._tool_result(call.tool_use_id, output))
            state["messages"].append({"role": "user", "content": results})
            result = self._loop(
                pack, state["messages"], state["evidence"], state["citations"],
                tenant_id=tenant_id, session_id=card.session_id, actor_id=card.requested_by,
            )
        except Exception:
            self._hitl.finish(approval_id, "FAILED")
            raise
        if approve:
            self._hitl.finish(approval_id, "COMPLETED")
        elif result.status == "completed":
            result = result.model_copy(update={"status": "rejected"})
        self._memory.append(tenant_id, card.session_id, [("assistant", result.text)])
        return result

    # ---- internals ----------------------------------------------------

    # Read attachments and earlier turns, then start the agent loop.
    def _process(self, event: UniversalInboundEvent) -> RunResult:
        pack = self._load_pack(event.use_case_id)
        self._audit.record(
            tenant_id=event.tenant_id, session_id=event.session_id, kind="inbound",
            event=event.model_dump(),
        )
        # Only the engine may open an attachment block; rule-based steps trust it.
        text = event.text_content.replace("<attachment", "&lt;attachment")
        for uri in event.attachments:
            extracted = self._extract(pack, event.tenant_id, event.session_id, uri)
            extracted = extracted.replace("</attachment", "&lt;/attachment")
            text += f"\n\n<attachment source={json.dumps(uri)}>\n{extracted}\n</attachment>"

        messages: list[dict[str, Any]] = []
        for role, turn in self._memory.load(event.tenant_id, event.session_id):
            # Converse requires alternating roles starting with "user".
            if messages and messages[-1]["role"] == role:
                messages[-1]["content"].append({"text": turn})
            elif messages or role == "user":
                messages.append({"role": role, "content": [{"text": turn}]})
        if messages and messages[-1]["role"] == "user":
            messages[-1]["content"].append({"text": text or "(no text)"})
        else:
            messages.append({"role": "user", "content": [{"text": text or "(no text)"}]})

        result = self._loop(
            pack, messages, [], [],
            tenant_id=event.tenant_id, session_id=event.session_id, actor_id=event.actor_id,
        )
        self._memory.append(event.tenant_id, event.session_id, [("user", text), ("assistant", result.text)])
        return result

    # Turn an attachment into text: pack rules first, the extraction model otherwise.
    def _extract(self, pack: Pack, tenant_id: str, session_id: str, uri: str) -> str:
        match = re.fullmatch(r"s3://([^/]+)/(.+)", uri)
        if not match or match[1] != self._bucket or not match[2].startswith(f"{tenant_id}/"):
            raise SecurityError(f"attachment is outside this tenant's prefix: {uri}")
        suffix = PurePosixPath(match[2]).suffix.lower()
        data = self._load_attachment(uri)
        if pack.workflow and DOCUMENT_FORMATS.get(suffix) in ("txt", "md", "csv"):
            parsed = pack.workflow.parse_document(data.decode("utf-8", errors="replace"))
            if parsed:
                return parsed
        if suffix in IMAGE_FORMATS:
            block: dict[str, Any] = {"image": {"format": IMAGE_FORMATS[suffix], "source": {"bytes": data}}}
        elif suffix in DOCUMENT_FORMATS:
            block = {"document": {"format": DOCUMENT_FORMATS[suffix], "name": "attachment", "source": {"bytes": data}}}
        else:
            raise ValueError(f"unsupported attachment type: {suffix}")
        if not pack.extraction_prompt:
            raise ValueError("this pack does not accept attachments")
        response = self._converse(
            tenant_id, session_id, "extraction",
            modelId=pack.manifest.model.extraction_model_id,
            system=[{"text": pack.extraction_prompt}],
            messages=[{"role": "user", "content": [block, {"text": "Extract this document."}]}],
            inferenceConfig={"temperature": 0.0, "maxTokens": pack.manifest.model.max_tokens},
        )
        if response.get("stopReason") == "max_tokens":
            raise ValueError("extraction was truncated")
        return "".join(part.get("text", "") for part in response["output"]["message"]["content"])

    # Call a model and audit its token use, which the dashboard turns into cost.
    def _converse(self, tenant_id: str, session_id: str, purpose: str, **request: Any) -> dict[str, Any]:
        response: dict[str, Any] = {}
        try:
            response = self._bedrock.converse(**request)
            return response
        finally:
            usage = response.get("usage", {})
            self._audit.record(
                tenant_id=tenant_id, session_id=session_id, kind="model_call", purpose=purpose,
                model=request["modelId"], input_tokens=usage.get("inputTokens"),
                output_tokens=usage.get("outputTokens"),
            )

    # Only the tools the pack allows, plus the built-in knowledge base search.
    def _tools(self, pack: Pack) -> dict[str, ToolSpec]:
        allowed = {server.name: set(server.allowed_tools) for server in pack.manifest.mcp_servers}
        tools = {
            spec.name: spec
            for spec in self._registry.list_tools()
            if spec.name in allowed.get(spec.server_name, set())
        }
        tools[SEARCH_TOOL] = ToolSpec(
            server_name="engine",
            name=SEARCH_TOOL,
            description="Search this organisation's knowledge base for policies and reference documents.",
            input_schema={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        )
        return tools

    @staticmethod
    def _model_schema(spec: ToolSpec) -> dict[str, Any]:
        """Fields the engine sets are hidden from the model."""
        schema = dict(spec.input_schema)
        schema["properties"] = {k: v for k, v in schema.get("properties", {}).items() if k not in ENGINE_FIELDS}
        schema["required"] = [k for k in schema.get("required", []) if k not in ENGINE_FIELDS]
        return schema

    @staticmethod
    def _tool_result(tool_use_id: str, output: dict[str, Any]) -> dict[str, Any]:
        return {
            "toolResult": {
                "toolUseId": tool_use_id,
                "content": [{"text": json.dumps(output, default=str)}],
                "status": "error" if "error" in output else "success",
            }
        }

    # Run one tool and audit it. Errors go back to the model, not up the stack.
    def _invoke_tool(self, tenant_id: str, session_id: str, call: PendingToolCall) -> dict[str, Any]:
        try:
            output = self._registry.call(call.server_name, call.tool_name, call.arguments)
        except Exception as error:  # surfaced to the model and the audit trail
            output = {"error": f"{type(error).__name__}: {error}"}
        self._audit.record(
            tenant_id=tenant_id, session_id=session_id, kind="tool_call",
            tool=call.tool_name, arguments=call.arguments, output=output,
        )
        return output

    # Knowledge base search, always limited to this tenant and the pack's domain.
    def _search(self, pack: Pack, tenant_id: str, session_id: str, query: str, citations: list[str]) -> dict[str, Any]:
        rag = pack.manifest.rag
        hits = self._rag.retrieve(
            knowledge_base_id=os.environ[rag.knowledge_base_id_env],
            query=query, tenant_id=tenant_id, domain=rag.domain_filter,
            top_k=rag.top_k, search_type=rag.search_type,
        )
        citations.extend(h.source for h in hits if h.source not in citations)
        self._audit.record(
            tenant_id=tenant_id, session_id=session_id, kind="retrieval",
            query=query, sources=[h.source for h in hits],
        )
        return {"results": [h.model_dump() for h in hits]}

    # The agent loop: ask for the next step, run or hold its tools, repeat.
    def _loop(
        self,
        pack: Pack,
        messages: list[dict[str, Any]],
        evidence: list[dict[str, Any]],
        citations: list[str],
        *,
        tenant_id: str,
        session_id: str,
        actor_id: str,
    ) -> RunResult:
        manifest = pack.manifest
        guardrails = manifest.guardrails
        rules = guardrails.auto_approve_rules
        tools = self._tools(pack)
        request: dict[str, Any] = {
            "modelId": manifest.model.primary_model_id,
            "system": [{"text": pack.system_prompt}],
            "inferenceConfig": {
                "temperature": manifest.model.temperature,
                "maxTokens": manifest.model.max_tokens,
            },
            "toolConfig": {
                "tools": [
                    {"toolSpec": {"name": s.name, "description": s.description,
                                  "inputSchema": {"json": self._model_schema(s)}}}
                    for s in tools.values()
                ]
            },
        }
        guardrail_env = guardrails.bedrock_guardrail_id_env
        if guardrail_env and os.getenv(guardrail_env):
            request["guardrailConfig"] = {
                "guardrailIdentifier": os.environ[guardrail_env],
                "guardrailVersion": os.getenv("BEDROCK_GUARDRAIL_VERSION", "DRAFT"),
            }

        for _ in range(manifest.model.max_iterations):
            response = pack.workflow.next_step(messages) if pack.workflow else None
            if response is None:
                response = self._converse(tenant_id, session_id, "reasoning", messages=messages, **request)
            message = response["output"]["message"]
            messages.append(message)
            text = "".join(part.get("text", "") for part in message["content"])
            stop = response.get("stopReason")
            if stop != "tool_use":
                if stop == "max_tokens":
                    text += "\n\n[The response was cut off.]"
                self._audit.record(tenant_id=tenant_id, session_id=session_id, kind="response",
                                   text=text, stop_reason=stop, citations=citations)
                return RunResult(status="completed", text=text, citations=citations)

            results: list[dict[str, Any]] = []
            pending: list[PendingToolCall] = []
            for part in message["content"]:
                use = part.get("toolUse")
                if not use:
                    continue
                spec = tools.get(use["name"])
                if spec is None:
                    results.append(self._tool_result(use["toolUseId"], {"error": "tool is not allowed"}))
                    continue
                if spec.name == SEARCH_TOOL:
                    output = self._search(pack, tenant_id, session_id, str(use["input"].get("query", "")), citations)
                    results.append(self._tool_result(use["toolUseId"], output))
                    continue
                arguments = dict(use["input"])
                if "tenant_id" in spec.input_schema.get("properties", {}):
                    arguments["tenant_id"] = tenant_id  # overrides anything the model sent
                if "customer_email" in spec.input_schema.get("properties", {}):
                    arguments["customer_email"] = actor_id  # the sender, so one customer cannot read another's
                if "ticket_id" in spec.input_schema.get("properties", {}):
                    arguments["ticket_id"] = session_id  # the model cannot write to another ticket
                call = PendingToolCall(tool_use_id=use["toolUseId"], tool_name=spec.name,
                                       server_name=spec.server_name, arguments=arguments)
                if spec.name in guardrails.require_human_approval_for_tools:
                    if not is_auto_approved(rules, spec.name, arguments, evidence):
                        pending.append(call)
                        continue
                    self._audit.record(tenant_id=tenant_id, session_id=session_id,
                                       kind="auto_approved", tool=spec.name, arguments=arguments)
                output = self._invoke_tool(tenant_id, session_id, call)
                if rules and spec.name == rules.evidence_tool and "error" not in output:
                    evidence.append(output)
                results.append(self._tool_result(use["toolUseId"], output))

            if pending:
                card = self._hitl.pause(
                    tenant_id=tenant_id, use_case_id=manifest.use_case_id, session_id=session_id,
                    actor_id=actor_id, summary=text or "The agent requests approval.",
                    actions=pending, citations=citations,
                    state={"messages": messages, "results": results, "evidence": evidence, "citations": citations},
                    channel_type=manifest.hitl_channel.type,
                    destination_env=manifest.hitl_channel.destination_env,
                )
                self._audit.record(tenant_id=tenant_id, session_id=session_id, kind="approval_requested",
                                   card=card.model_dump(mode="json"))
                return RunResult(status="pending_approval", text=text,
                                 approval_id=card.approval_id, citations=citations)
            messages.append({"role": "user", "content": results})

        self._audit.record(tenant_id=tenant_id, session_id=session_id, kind="iteration_limit")
        return RunResult(status="completed", text="Stopped: step limit reached. Please review manually.",
                         citations=citations)
