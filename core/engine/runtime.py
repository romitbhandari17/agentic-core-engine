"""AgentCore Runtime HTTP contract: POST /invocations and GET /ping on :8080."""

import json
import os
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import boto3

from core.channels.slack_teams_adapter import send_card
from core.engine.audit_logger import AuditLogger, log
from core.engine.errors import ApprovalError, SecurityError
from core.engine.hitl_manager import HitlManager
from core.engine.mcp_registry import GatewayRegistry
from core.engine.memory import AgentCoreMemory
from core.engine.orchestrator import Orchestrator
from core.engine.rag_client import RagClient
from core.engine.stores import DynamoStore
from core.schemas.event import UniversalInboundEvent


# Wire the AWS clients once per container.
@lru_cache(maxsize=1)
def build_orchestrator() -> Orchestrator:
    region = os.environ["AWS_REGION"]
    session = boto3.Session(region_name=region)
    dynamodb = session.resource("dynamodb")
    s3 = session.client("s3")

    def load_attachment(uri: str) -> bytes:
        bucket, key = uri.removeprefix("s3://").split("/", 1)
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read()

    return Orchestrator(
        bedrock=session.client("bedrock-runtime"),
        rag=RagClient(session.client("bedrock-agent-runtime")),
        registry=GatewayRegistry(os.environ["GATEWAY_URL"], region),
        hitl=HitlManager(DynamoStore(dynamodb.Table(os.environ["APPROVAL_TABLE"]), "approval_id"), send_card),
        audit=AuditLogger(dynamodb.Table(os.environ["AUDIT_TABLE"])),
        memory=AgentCoreMemory(session.client("bedrock-agentcore"), os.environ["MEMORY_ID"]),
        idempotency=DynamoStore(dynamodb.Table(os.environ["IDEMPOTENCY_TABLE"]), "pk"),
        attachment_loader=load_attachment,
        attachment_bucket=os.environ["ATTACHMENTS_BUCKET"],
    )


# Route a payload: new event, or resume after approval.
def dispatch(payload: dict[str, Any], orchestrator: Orchestrator) -> dict[str, Any]:
    action = payload.get("action", "event")
    if action == "event":
        event = UniversalInboundEvent.model_validate(payload["event"])
        enabled = [p for p in os.getenv("ENABLED_PACKS", "").split(",") if p]
        if enabled and event.use_case_id not in enabled:
            raise SecurityError(f"use case is not enabled: {event.use_case_id}")
        result = orchestrator.handle_event(event)
    elif action == "resume":
        if not isinstance(payload.get("approve"), bool):
            raise ValueError("approve must be a boolean")
        result = orchestrator.resume(
            approval_id=payload["approval_id"], tenant_id=payload["tenant_id"],
            approve=payload["approve"], approver_id=payload["approver_id"],
        )
    else:
        raise ValueError(f"unknown action: {action}")
    return result.model_dump()


# HTTP layer: /ping and /invocations.
class Handler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._reply(200, {"status": "Healthy"}) if self.path == "/ping" else self._reply(404, {})

    def do_POST(self) -> None:
        if self.path != "/invocations":
            return self._reply(404, {})
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            self._reply(200, dispatch(payload, build_orchestrator()))
        except SecurityError as error:
            log.warning("security_error", error=str(error))
            self._reply(403, {"error": str(error)})
        except ApprovalError as error:
            self._reply(409, {"error": str(error)})
        except (ValueError, KeyError) as error:
            self._reply(400, {"error": str(error)})
        except Exception:
            log.exception("invocation_failed")
            self._reply(500, {"error": "internal error"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
