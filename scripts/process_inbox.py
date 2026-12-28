"""Send every invoice in a local folder to the deployed agent.

    python -m scripts.process_inbox            # ./inbox once
    python -m scripts.process_inbox --watch    # keep checking every 10 seconds

A file that was already processed returns its earlier result. Use --rerun to process it again;
the ERP still refuses a second bill for the same vendor and invoice number.
"""

import argparse
import hashlib
import time
from pathlib import Path

from scripts import aws_stack

SUPPORTED = {".pdf", ".txt", ".png", ".jpg", ".jpeg"}


def process(path: Path, salt: str) -> None:
    data = path.read_bytes()
    digest = hashlib.sha256(data + salt.encode()).hexdigest()[:32]
    key = f"{aws_stack.TENANT}/inbound/{digest}/0{path.suffix.lower()}"
    bucket = aws_stack.outputs()["documents_bucket"]
    aws_stack.session().client("s3").put_object(Bucket=bucket, Key=key, Body=data)
    event = {"event_id": f"inbox-{digest}", "tenant_id": aws_stack.TENANT, "use_case_id": "ap_reconciliation",
             "channel": "webhook", "session_id": f"inbox-{digest}", "actor_id": aws_stack.caller(),
             "text_content": "Reconcile this invoice.", "attachments": [f"s3://{bucket}/{key}"]}
    result = aws_stack.invoke({"action": "event", "event": event}, f"inbox-{digest}")
    print(f"\n{path.name}: {result.get('status', 'error')}\n{result.get('text') or result.get('error', '')}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", nargs="?", type=Path, default=aws_stack.ROOT / "inbox")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--rerun", action="store_true")
    args = parser.parse_args()
    args.folder.mkdir(exist_ok=True)
    salt = str(time.time()) if args.rerun else ""
    seen: set[tuple[str, float]] = set()
    while True:
        for path in sorted(args.folder.iterdir()):
            mark = (path.name, path.stat().st_mtime)
            if not path.is_file() or path.suffix.lower() not in SUPPORTED or mark in seen:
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
