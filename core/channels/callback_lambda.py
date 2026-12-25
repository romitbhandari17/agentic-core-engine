"""Approval callbacks: Slack buttons and POST /approve/{approval_id}.

Standard library and boto3 only, so Terraform can zip this single file.
"""

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request
from typing import Any

import boto3
from botocore.config import Config


# Reject forged or replayed Slack requests.
def verify_slack(secret: str, timestamp: str, body: str, signature: str, now: float | None = None) -> bool:
    if not secret or not timestamp.isdigit() or abs((now or time.time()) - int(timestamp)) > 300:
        return False
    digest = hmac.new(secret.encode(), f"v0:{timestamp}:{body}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"v0={digest}", signature)


def _response(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return {"statusCode": status, "body": json.dumps(body), "headers": {"Content-Type": "application/json"}}


def _signing_secret() -> str:
    value = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["SLACK_SECRET_ARN"])
    return json.loads(value["SecretString"])["signing_secret"]


def _queue(context: Any, job: dict[str, Any]) -> None:
    # Slack needs an answer within 3 seconds; the agent run happens asynchronously.
    boto3.client("lambda").invoke(
        FunctionName=context.invoked_function_arn, InvocationType="Event",
        Payload=json.dumps({"job": job}).encode(),
    )


# Resume the agent and post the outcome back to Slack.
def _run(job: dict[str, Any]) -> None:
    response_url = job.pop("response_url", None)
    session = "resume-" + hashlib.sha256(job["approval_id"].encode()).hexdigest()
    try:
        # A client retry would re-send the decision while the first run is still going.
        client = boto3.client("bedrock-agentcore", config=Config(read_timeout=870, retries={"total_max_attempts": 1}))
        output = client.invoke_agent_runtime(
            agentRuntimeArn=os.environ["AGENT_RUNTIME_ARN"], runtimeSessionId=session,
            payload=json.dumps({"action": "resume", **job}).encode(),
        )
        result = json.loads(output["response"].read())
        message = result.get("text") or result.get("error") or result.get("status", "done")
    except Exception as error:
        print(json.dumps({"event": "resume_failed", "approval_id": job["approval_id"], "error": str(error)}))
        message = f"Could not process approval {job['approval_id']}. It may already be decided."
    if response_url and response_url.startswith("https://hooks.slack.com/"):
        request = urllib.request.Request(
            response_url, data=json.dumps({"text": message[:3000], "replace_original": False}).encode(),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(request, timeout=10).close()


# Entry point: Slack button, IAM approve route, or the queued job.
def handler(event: dict[str, Any], context: Any) -> dict[str, Any] | None:
    # API Gateway requests always carry requestContext; only a direct self-invoke has a bare job.
    if "job" in event and "requestContext" not in event:
        _run(event["job"])
        return None

    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()

    try:
        if event.get("rawPath", "").endswith("/slack/interactions"):
            headers = {k.lower(): v for k, v in event.get("headers", {}).items()}
            if not verify_slack(_signing_secret(), headers.get("x-slack-request-timestamp", ""), body,
                                headers.get("x-slack-signature", "")):
                return _response(401, {"error": "bad signature"})
            payload = json.loads(urllib.parse.parse_qs(body)["payload"][0])
            action = payload["actions"][0]
            user = payload["user"]["id"]
            allowed = [a for a in os.getenv("ALLOWED_APPROVER_IDS", "").split(",") if a]
            if allowed and user not in allowed:
                return _response(200, {"response_type": "ephemeral", "text": "You are not an approver."})
            if action["action_id"] not in ("approve", "reject"):
                return _response(400, {"error": "unknown action"})
            value = json.loads(action["value"])
            job = {"approval_id": value["approval_id"], "tenant_id": value["tenant_id"],
                   "approve": action["action_id"] == "approve", "approver_id": f"slack:{user}",
                   "response_url": payload.get("response_url")}
        else:  # IAM-authorized route
            data = json.loads(body)
            if not isinstance(data.get("approve"), bool):
                return _response(400, {"error": "approve must be true or false"})
            job = {"approval_id": event["pathParameters"]["approval_id"], "tenant_id": data["tenant_id"],
                   "approve": data["approve"],
                   "approver_id": event["requestContext"]["authorizer"]["iam"]["userArn"]}
    except (KeyError, ValueError, IndexError):
        return _response(400, {"error": "malformed request"})

    _queue(context, job)
    return _response(200, {"text": "Decision received. Processing."})
