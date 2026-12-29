"""Shared by the local scripts: read the deployed stack and call the agent."""

import json
import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[1]
TENANT = os.getenv("CLIENT_NAME", "self")


@lru_cache(maxsize=1)
def outputs() -> dict[str, Any]:
    raw = subprocess.run(["terraform", f"-chdir={ROOT / 'infra'}", "output", "-json"],
                         check=True, capture_output=True, text=True).stdout
    values = {key: item["value"] for key, item in json.loads(raw).items()}
    if not values.get("agent_runtime_arn"):
        raise SystemExit("No agent runtime yet. Finish the deploy steps in docs/deploy-aws.md.")
    return values


def session() -> boto3.Session:
    return boto3.Session(region_name=outputs()["agent_runtime_arn"].split(":")[3])


def table(kind: str) -> Any:
    return session().resource("dynamodb").Table(f"agent-os-{TENANT}-{kind}")


def caller() -> str:
    return session().client("sts").get_caller_identity()["Arn"]


def invoke(payload: dict[str, Any], session_id: str) -> dict[str, Any]:
    # No automatic retry: it would send the same request while the first is still running.
    client = session().client("bedrock-agentcore",
                              config=Config(read_timeout=870, retries={"total_max_attempts": 1}))
    response = client.invoke_agent_runtime(
        agentRuntimeArn=outputs()["agent_runtime_arn"], runtimeSessionId=session_id,
        payload=json.dumps(payload).encode(),
    )
    return json.loads(response["response"].read())
