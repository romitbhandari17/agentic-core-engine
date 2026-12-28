"""Local dashboard with live approvals: python -m scripts.dashboard, then http://127.0.0.1:8765

Listens on this computer only and acts with your AWS login, so whoever can use this computer can approve.
"""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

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


def state() -> dict[str, Any]:
    pending = [json.loads(item["card"]) for item in scan("approvals")
               if item["status"] == "PENDING" and int(item["expires_at"]) > time.time()]
    records = [{k: item[k] for k in ("pk", "sk", "kind", "detail")} for item in scan("audit")]
    return {"records": records, "pending": sorted(pending, key=lambda card: card["expires_at"])}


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
        if self.path != "/api/decide":
            return self._json(404, {})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if not isinstance(body.get("approve"), bool):
                return self._json(400, {"error": "approve must be true or false"})
            self._json(200, decide(str(body["approval_id"]), body["approve"]))
        except Exception as error:
            self._json(502, {"error": str(error)})


if __name__ == "__main__":
    aws_stack.outputs()  # fail early if nothing is deployed
    print(f"Dashboard: http://127.0.0.1:{PORT}/#approvals")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
