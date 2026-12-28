import time
from typing import Any

from pydantic import BaseModel

from core.engine.errors import SecurityError


# A retrieved chunk and where it came from.
class Citation(BaseModel):
    source: str
    text: str
    score: float = 0.0


# Refuses to build a query without both tenant and domain.
def build_retrieval_filter(tenant_id: str, domain: str) -> dict[str, Any]:
    if not tenant_id or not tenant_id.strip():
        raise SecurityError("retrieval without tenant_id is forbidden")
    if not domain or not domain.strip():
        raise SecurityError("retrieval without a domain is forbidden")
    return {
        "andAll": [
            {"equals": {"key": "tenant_id", "value": tenant_id}},
            {"equals": {"key": "domain", "value": domain}},
        ]
    }


# Bedrock Knowledge Base retrieval.
class RagClient:
    def __init__(self, client: Any) -> None:
        self._client = client  # boto3 "bedrock-agent-runtime"

    # A paused database rejects the first calls while it wakes up.
    def _retrieve(self, **request: Any) -> dict[str, Any]:
        for _ in range(6):
            try:
                return self._client.retrieve(**request)
            except Exception as error:
                if not any(word in str(error).lower() for word in ("resuming", "auto-pause")):
                    raise
                time.sleep(10)
        return self._client.retrieve(**request)

    def retrieve(
        self,
        *,
        knowledge_base_id: str,
        query: str,
        tenant_id: str,
        domain: str,
        top_k: int = 5,
        search_type: str = "HYBRID",
    ) -> list[Citation]:
        retrieval_filter = build_retrieval_filter(tenant_id, domain)
        response = self._retrieve(
            knowledgeBaseId=knowledge_base_id,
            retrievalQuery={"text": query},
            retrievalConfiguration={
                "vectorSearchConfiguration": {
                    "numberOfResults": top_k,
                    "overrideSearchType": search_type,
                    "filter": retrieval_filter,
                }
            },
        )
        citations = []
        for result in response.get("retrievalResults", []):
            metadata = result.get("metadata", {})
            # Second check: never pass on a chunk that is not labelled for this tenant.
            if metadata.get("tenant_id") != tenant_id or metadata.get("domain") != domain:
                continue
            citations.append(
                Citation(
                    source=result.get("location", {}).get("s3Location", {}).get("uri", "unknown"),
                    text=result.get("content", {}).get("text", ""),
                    score=result.get("score", 0.0),
                )
            )
        return citations
