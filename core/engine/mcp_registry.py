"""Tool discovery and invocation: AgentCore Gateway in AWS, in-process for local runs."""

import asyncio
import importlib
import json
from typing import Any, Protocol

from pydantic import BaseModel

SEPARATOR = "___"  # AgentCore Gateway names tools "<target>___<tool>"


# One tool as the engine sees it, wherever it is hosted.
class ToolSpec(BaseModel):
    server_name: str
    name: str
    description: str
    input_schema: dict[str, Any]


# Interface both registries implement.
class ToolRegistry(Protocol):
    def list_tools(self) -> list[ToolSpec]: ...
    def call(self, server_name: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class LocalRegistry:
    """Loads mcp_servers.<name>.tools directly. For tests and local demos."""

    def __init__(self, server_names: list[str]) -> None:
        self._sets = {}
        for name in server_names:
            try:
                module = importlib.import_module(f"mcp_servers.{name}.tools")
            except ModuleNotFoundError as error:
                if error.name not in (f"mcp_servers.{name}", f"mcp_servers.{name}.tools"):
                    raise
                continue  # server not built or not purchased
            self._sets[name] = module.TOOLS

    def list_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                server_name=server,
                name=tool.name,
                description=tool.description,
                input_schema=tool.input_schema(),
            )
            for server, toolset in self._sets.items()
            for tool in toolset.tools.values()
        ]

    def call(self, server_name: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._sets[server_name].call(tool_name, arguments)


class GatewayRegistry:
    """MCP over streamable HTTP to AgentCore Gateway, signed with SigV4."""

    def __init__(self, url: str, region: str) -> None:
        self._url = url
        self._region = region

    def _run(self, operation: Any) -> Any:
        import boto3
        import httpx2
        from botocore.auth import SigV4Auth
        from botocore.awsrequest import AWSRequest
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        credentials = boto3.Session().get_credentials()
        region = self._region

        class SigV4(httpx2.Auth):
            requires_request_body = True

            def auth_flow(self, request):  # type: ignore[no-untyped-def]
                headers = {}
                if "content-type" in request.headers:
                    headers["content-type"] = request.headers["content-type"]
                signed = AWSRequest(
                    method=request.method, url=str(request.url), data=request.content, headers=headers
                )
                SigV4Auth(credentials.get_frozen_credentials(), "bedrock-agentcore", region).add_auth(signed)
                request.headers.update(dict(signed.headers))
                yield request

        async def main() -> Any:
            async with httpx2.AsyncClient(auth=SigV4(), timeout=60) as http:
                async with streamable_http_client(self._url, http_client=http) as streams:
                    async with ClientSession(streams[0], streams[1]) as session:
                        await session.initialize()
                        return await operation(session)

        return asyncio.run(main())

    def list_tools(self) -> list[ToolSpec]:
        async def operation(session: Any) -> list[Any]:
            tools, cursor = [], None
            while True:
                page = await session.list_tools(cursor=cursor) if cursor else await session.list_tools()
                tools.extend(page.tools)
                cursor = getattr(page, "next_cursor", None)
                if not cursor:
                    return tools

        specs = []
        for tool in self._run(operation):
            if SEPARATOR not in tool.name:
                continue
            target, name = tool.name.split(SEPARATOR, 1)
            specs.append(
                ToolSpec(
                    server_name=target.replace("-", "_"),
                    name=name,
                    description=tool.description or name,
                    input_schema=tool.input_schema,
                )
            )
        return specs

    def call(self, server_name: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        full_name = f"{server_name.replace('_', '-')}{SEPARATOR}{tool_name}"

        async def operation(session: Any) -> Any:
            return await session.call_tool(full_name, arguments)

        result = self._run(operation)
        text = "".join(getattr(block, "text", "") for block in result.content)
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = {"text": text}
        if not isinstance(data, dict):
            data = {"result": data}
        if result.is_error:
            data.setdefault("error", text)
        return data
