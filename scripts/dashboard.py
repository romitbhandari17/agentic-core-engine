"""Local dashboard with live approvals: python -m scripts.dashboard, then http://127.0.0.1:8765

Listens on this computer only and acts with your AWS login, so whoever can use this computer can approve.
"""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from botocore.config import Config
from botocore.exceptions import ClientError

from scripts import aws_stack

PORT = 8765
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


def scan(kind: str) -> list[dict[str, Any]]:
    pages = {"ConsistentRead": True}
    items: list[dict[str, Any]] = []
    table = aws_stack.table(kind)
    while True:
        page = table.scan(**pages)
        items += page["Items"]
        if "LastEvaluatedKey" not in page:
            return items
        pages["ExclusiveStartKey"] = page["LastEvaluatedKey"]


# Emails that need a person, with short-lived links to their attachments.
def held_mail() -> list[dict[str, Any]]:
    try:
        items = scan("mail")
    except ClientError as error:  # email intake is off, or the operator role predates it
        if error.response["Error"]["Code"] in ("ResourceNotFoundException", "AccessDeniedException"):
            return []
        raise
    waiting = [i for i in items if i["status"] in ("HELD", "FAILED")
               or (i["status"] == "RECEIVED" and time.time() - int(i.get("updated_at", 0)) > 900)]
    if not waiting:
        return []
    s3 = aws_stack.session().client("s3", config=Config(signature_version="s3v4"))
    account = aws_stack.outputs()["agent_runtime_arn"].split(":")[4]
    bucket = f"agent-os-{aws_stack.TENANT}-mail-{account}"

    def link(key: str) -> str:  # always a download, never shown in the browser
        return s3.generate_presigned_url("get_object", ExpiresIn=900, Params={
            "Bucket": bucket, "Key": key, "ResponseContentDisposition": "attachment"})

    return [{**{k: i.get(k, "") for k in ("id", "route", "status", "kind", "reason", "sender", "subject")},
             "routes": list(i.get("routes") or [i["route"]]),
             "received_at": int(i["received_at"]),
             "files": [{"name": "whole email", "url": link(f"raw/{i['id']}")}]
                      + [{"name": n, "url": link(f"files/{i['id']}/{n}")} for n in i.get("files", [])]}
            for i in sorted(waiting, key=lambda i: int(i["received_at"]))]


# Hand a person's decision to the mail Lambda. It runs on its own; the list updates when it finishes.
def release(message_id: str, approve: bool, kind: str | None) -> dict[str, Any]:
    payload = {"action": "release", "id": message_id, "approve": approve, "kind": kind,
               "approver": aws_stack.caller()}
    aws_stack.session().client("lambda").invoke(FunctionName=f"agent-os-{aws_stack.TENANT}-mail",
                                                InvocationType="Event", Payload=json.dumps(payload).encode())
    return {"status": "Sent. The list updates when it has been processed."}


def state() -> dict[str, Any]:
    pending = [json.loads(item["card"]) for item in scan("approvals")
               if item["status"] == "PENDING" and int(item["expires_at"]) > time.time()]
    records = [{k: item[k] for k in ("pk", "sk", "kind", "detail")} for item in scan("audit")]
    return {"records": records, "pending": sorted(pending, key=lambda card: card["expires_at"]),
            "mail": held_mail()}


def decide(approval_id: str, approve: bool) -> dict[str, Any]:
    item = aws_stack.table("approvals").get_item(Key={"approval_id": approval_id}).get("Item")
    if not item:
        return {"error": "unknown approval"}
    return aws_stack.invoke(
        {"action": "resume", "approval_id": approval_id, "tenant_id": item["tenant_id"],
         "approve": approve, "approver_id": aws_stack.caller()},
        f"resume-{approval_id}".ljust(33, "0"),
    )


class Handler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")  # no other site may frame the approve buttons
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, body: dict[str, Any]) -> None:
        self._reply(status, json.dumps(body, default=str).encode())

    def do_GET(self) -> None:
        # Checking Host stops another website reaching this server through a rebound DNS name.
        if self.headers.get("Host") not in HOSTS:
            return self._json(403, {"error": "forbidden"})
        if self.path == "/":
            return self._reply(200, (aws_stack.ROOT / "ui" / "index.html").read_bytes(), "text/html; charset=utf-8")
        if self.path != "/api/state":
            return self._json(404, {})
        try:
            self._json(200, state())
        except Exception as error:
            self._json(502, {"error": str(error)})

    def do_POST(self) -> None:
        # Only this page may decide: same origin and a JSON body, which other sites cannot send here.
        origin = self.headers.get("Origin", "").removeprefix("http://")
        if (self.headers.get("Host") not in HOSTS or origin not in HOSTS
                or self.headers.get("Content-Type") != "application/json"):
            return self._json(403, {"error": "forbidden"})
        if self.path not in ("/api/decide", "/api/mail"):
            return self._json(404, {})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if not isinstance(body.get("approve"), bool):
                return self._json(400, {"error": "approve must be true or false"})
            if self.path == "/api/mail":
                return self._json(200, release(str(body["id"]), body["approve"], body.get("kind")))
            self._json(200, decide(str(body["approval_id"]), body["approve"]))
        except Exception as error:
            self._json(502, {"error": str(error)})


if __name__ == "__main__":
    aws_stack.outputs()  # fail early if nothing is deployed
    print(f"Dashboard: http://127.0.0.1:{PORT}/#approvals")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
