"""Send every ticket in a local folder to the deployed support agent.

    python -m scripts.process_support_inbox            # ./support_inbox once
    python -m scripts.process_support_inbox --watch    # keep checking every 10 seconds

A ticket is a text file with "From:" and "Subject:" lines, a blank line, then the message. The file name is
the ticket number. A file that was already processed returns its earlier result; use --rerun to repeat it.
"""

import argparse
import hashlib
import re
import time
from email import message_from_string, policy
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from scripts import aws_stack


def ticket_event(path: Path, tenant_id: str, salt: str = "") -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig")
    message = message_from_string(text, policy=policy.default)
    sender = parseaddr(str(message["From"] or ""))[1].lower()
    body = message.get_payload().strip()
    if "@" not in sender or not body:
        raise ValueError('needs a "From:" line with an email address, a blank line and a message')
    name = re.sub(r"[^A-Za-z0-9_-]", "-", path.stem)[:40]
    # The sender is part of the session, so a reused file name never shows one customer another's history.
    session_id = f"{name}-{hashlib.sha256(sender.encode()).hexdigest()[:8]}"
    digest = hashlib.sha256(f"{name}\n{text}{salt}".encode()).hexdigest()[:32]
    return {"event_id": f"ticket-{digest}", "tenant_id": tenant_id, "use_case_id": "customer_support",
            "channel": "webhook", "session_id": session_id, "actor_id": sender,
            "text_content": f"Subject: {message['Subject'] or ''}\n\n{body}"}


def process(path: Path, salt: str) -> None:
    event = ticket_event(path, aws_stack.TENANT, salt)
    result = aws_stack.invoke({"action": "event", "event": event}, f"support-{event['event_id']}")
    print(f"\n{path.name}: {result.get('status', 'error')}\n{result.get('text') or result.get('error', '')}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", nargs="?", type=Path, default=aws_stack.ROOT / "support_inbox")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--rerun", action="store_true")
    args = parser.parse_args()
    args.folder.mkdir(exist_ok=True)
    salt = str(time.time()) if args.rerun else ""
    seen: set[tuple[str, float]] = set()
    while True:
        for path in sorted(args.folder.glob("*.txt")):
            mark = (path.name, path.stat().st_mtime)
            if mark in seen:
                continue
            try:
                process(path, salt)
                seen.add(mark)
            except Exception as error:  # keep going; a watched folder retries on the next pass
                print(f"\n{path.name}: failed: {error}")
        if not args.watch:
            return
        time.sleep(10)


if __name__ == "__main__":
    main()
