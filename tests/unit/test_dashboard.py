import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from typing import Any

import pytest
from botocore.exceptions import ClientError

from scripts import dashboard


class Session:
    def __init__(self) -> None:
        self.invoked: list[dict[str, Any]] = []

    def client(self, name: str, **_: Any) -> "Session":
        return self

    def generate_presigned_url(self, operation: str, ExpiresIn: int, Params: dict[str, str]) -> str:
        assert Params["ResponseContentDisposition"] == "attachment"  # never rendered in the browser
        return f"https://x/{Params['Bucket']}/{Params['Key']}"

    def invoke(self, **request: Any) -> None:
        self.invoked.append(request)


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Session:
    session = Session()
    monkeypatch.setattr(dashboard.aws_stack, "session", lambda: session)
    monkeypatch.setattr(dashboard.aws_stack, "caller", lambda: "lead")
    monkeypatch.setattr(dashboard.aws_stack, "outputs",
                        lambda: {"agent_runtime_arn": "arn:aws:bedrock-agentcore:us-east-1:123:runtime/x"})
    return session


def mail(message_id: str, status: str, **extra: Any) -> dict[str, Any]:
    return {"id": message_id, "status": status, "route": "invoices", "received_at": 1, "files": ["a.pdf"], **extra}


def test_only_mail_that_needs_a_person_is_listed(aws: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    now = int(time.time())
    items = [mail("held", "HELD"), mail("failed", "FAILED"), mail("done", "DONE"), mail("no", "REJECTED"),
             mail("stuck", "RECEIVED", updated_at=now - 1000), mail("running", "RECEIVED", updated_at=now)]
    monkeypatch.setattr(dashboard, "scan", lambda kind: items)
    listed = dashboard.held_mail()
    assert {m["id"] for m in listed} == {"held", "failed", "stuck"}
    held = next(m for m in listed if m["id"] == "held")
    assert [f["name"] for f in held["files"]] == ["whole email", "a.pdf"] and held["routes"] == ["invoices"]
    assert held["files"][1]["url"].endswith("-mail-123/files/held/a.pdf")


@pytest.mark.parametrize("code", ["ResourceNotFoundException", "AccessDeniedException", "Throttling"])
def test_missing_mail_table_hides_the_list_but_other_errors_show(code: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def scan(kind: str) -> list[dict[str, Any]]:
        raise ClientError({"Error": {"Code": code}}, "Scan")

    monkeypatch.setattr(dashboard, "scan", scan)
    if code == "Throttling":
        with pytest.raises(ClientError):
            dashboard.held_mail()
    else:
        assert dashboard.held_mail() == []


def test_only_this_page_may_decide(aws: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
    host = f"127.0.0.1:{server.server_port}"
    monkeypatch.setattr(dashboard, "HOSTS", {host})
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def post(body: dict[str, Any], origin: str = f"http://{host}") -> int:
        request = urllib.request.Request(f"http://{host}/api/mail", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "Origin": origin})
        try:
            return urllib.request.urlopen(request, timeout=5).status
        except urllib.error.HTTPError as error:
            return error.code

    try:
        assert post({"id": "m1", "approve": True}, "http://evil.example") == 403
        assert post({"id": "m1", "approve": "yes"}) == 400
        assert not aws.invoked
        assert post({"id": "m1", "approve": True, "kind": "invoice"}) == 200
    finally:
        server.shutdown()
        server.server_close()
    sent = json.loads(aws.invoked[0]["Payload"])
    assert sent == {"action": "release", "id": "m1", "approve": True, "kind": "invoice", "approver": "lead"}
    assert aws.invoked[0]["InvocationType"] == "Event"
