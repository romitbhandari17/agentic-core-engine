"""Normalizes a raw inbound email (as stored by SES in S3) into the universal event."""

import hashlib
from email import message_from_bytes, policy
from email.utils import parseaddr
from pathlib import PurePosixPath
from typing import Callable

from core.schemas.event import UniversalInboundEvent

MAX_ATTACHMENT_BYTES = 4_500_000  # Converse document limit


def normalize_email(
    raw: bytes, *, tenant_id: str, use_case_id: str, bucket: str,
    upload: Callable[[str, bytes], None],
) -> UniversalInboundEvent:
    """tenant_id comes from the receiving address mapping, never from the message."""
    message = message_from_bytes(raw, policy=policy.default)
    message_id = str(message["Message-ID"] or hashlib.sha256(raw).hexdigest())
    digest = hashlib.sha256(message_id.encode()).hexdigest()[:32]
    body = message.get_body(preferencelist=("plain", "html"))

    attachments = []
    for index, part in enumerate(message.iter_attachments()):
        data = part.get_payload(decode=True) or b""
        if not data or len(data) > MAX_ATTACHMENT_BYTES:
            continue
        suffix = PurePosixPath(part.get_filename() or "").suffix.lower()
        key = f"{tenant_id}/inbound/{digest}/{index}{suffix}"
        upload(key, data)
        attachments.append(f"s3://{bucket}/{key}")

    return UniversalInboundEvent(
        event_id=message_id[:256], tenant_id=tenant_id, use_case_id=use_case_id, channel="email",
        session_id=f"email-{digest}", actor_id=parseaddr(str(message["From"]))[1],
        text_content=f"Subject: {message['Subject']}\n\n{body.get_content() if body else ''}",
        attachments=attachments,
    )
