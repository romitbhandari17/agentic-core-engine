import pytest

from core.engine.errors import SecurityError
from core.engine.rag_client import RagClient, build_retrieval_filter
from core.schemas.event import UniversalInboundEvent


def event(**overrides: object) -> UniversalInboundEvent:
    base = dict(event_id="e1", tenant_id="acme", use_case_id="ap_reconciliation", channel="email",
                session_id="s1", actor_id="a@example.com", text_content="hello")
    return UniversalInboundEvent(**{**base, **overrides})


@pytest.mark.parametrize("tenant", ["", "  "])
def test_retrieval_without_tenant_raises(harness, tenant) -> None:
    with pytest.raises(SecurityError):
        RagClient(harness.kb).retrieve(knowledge_base_id="k", query="q", tenant_id=tenant, domain="d")
    assert harness.kb.requests == []


def test_filter_shape() -> None:
    assert build_retrieval_filter("acme", "ap_contracts") == {"andAll": [
        {"equals": {"key": "tenant_id", "value": "acme"}},
        {"equals": {"key": "domain", "value": "ap_contracts"}},
    ]}


def test_foreign_chunks_are_dropped(harness) -> None:
    def chunk(tenant: str) -> dict:
        return {"content": {"text": tenant}, "metadata": {"tenant_id": tenant, "domain": "d"}}

    harness.kb.results = [chunk("acme"), chunk("other"), {"content": {"text": "unlabelled"}}]
    hits = RagClient(harness.kb).retrieve(knowledge_base_id="k", query="q", tenant_id="acme", domain="d")
    assert [h.text for h in hits] == ["acme"]


@pytest.mark.parametrize("uri", ["s3://docs/other/invoice.pdf", "s3://elsewhere/acme/invoice.pdf"])
def test_attachment_outside_tenant_prefix_is_refused(harness, uri) -> None:
    with pytest.raises(SecurityError):
        harness.engine.handle_event(event(attachments=[uri]))


@pytest.mark.parametrize("field", ["tenant_id", "use_case_id"])
def test_path_like_identifiers_are_rejected(field) -> None:
    with pytest.raises(ValueError):
        event(**{field: "../x"})
