"""Append-only trace: inputs, citations, tool calls, approvals."""

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog

structlog.configure(
    processors=[
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ]
)
log = structlog.get_logger("agent-os")


# One record per step, keyed tenant#session, to DynamoDB (or memory in tests) and logs.
class AuditLogger:
    def __init__(self, table: Any = None) -> None:
        self._table = table  # boto3 DynamoDB Table; IAM grants PutItem only
        self.records: list[dict[str, Any]] = []

    def record(self, *, tenant_id: str, session_id: str, kind: str, **detail: Any) -> None:
        now = datetime.now(timezone.utc).isoformat()
        item = {
            "pk": f"{tenant_id}#{session_id}",
            "sk": f"{now}#{uuid.uuid4().hex}",
            "tenant_id": tenant_id,
            "kind": kind,
            "detail": json.dumps(detail, default=str)[:300_000],
        }
        if self._table is None:
            self.records.append(item)
        else:
            self._table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
        log.info("audit", kind=kind, tenant_id=tenant_id, session_id=session_id)
