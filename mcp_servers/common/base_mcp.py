"""One tool definition serves three hosts: MCP SDK server, Gateway Lambda, and local calls."""

import inspect
import json
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field


# Base input for every tool; rejects unknown fields.
class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(min_length=1, description="Set by the platform")


# One tool: name, description, input model and handler.
@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[ToolInput]
    handler: Callable[[Any], dict[str, Any]]

    def input_schema(self) -> dict[str, Any]:
        """Flat JSON Schema (no $ref/anyOf), which AgentCore Gateway requires."""
        raw = self.input_model.model_json_schema()
        definitions = raw.get("$defs", {})

        def simplify(node: dict[str, Any]) -> dict[str, Any]:
            if "$ref" in node:
                node = {**definitions[node["$ref"].rsplit("/", 1)[-1]], **{k: v for k, v in node.items() if k != "$ref"}}
            if "anyOf" in node:
                chosen = next(o for o in node["anyOf"] if o.get("type") != "null")
                node = {**chosen, **{k: v for k, v in node.items() if k == "description"}}
                return simplify(node)
            out: dict[str, Any] = {"type": node.get("type", "object")}
            if node.get("description"):
                out["description"] = node["description"]
            if "properties" in node:
                out["properties"] = {k: simplify(v) for k, v in node["properties"].items()}
                out["required"] = node.get("required", [])
            if "items" in node:
                out["items"] = simplify(node["items"])
            return out

        schema = simplify(raw)
        schema.pop("description", None)
        return schema


# A connector: its tools, served locally, as a Lambda, or as an MCP server.
class ToolSet:
    def __init__(self, name: str, tools: list[Tool]) -> None:
        self.name = name
        self.tools = {tool.name: tool for tool in tools}

    def call(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool = self.tools.get(tool_name)
        if tool is None:
            return {"error": f"unknown tool: {tool_name}"}
        try:
            return tool.handler(tool.input_model.model_validate(arguments))
        except ValueError as error:  # includes pydantic ValidationError
            return {"error": str(error)}

    def gateway_schema(self) -> list[dict[str, Any]]:
        return [
            {"name": t.name, "description": t.description, "inputSchema": t.input_schema()}
            for t in self.tools.values()
        ]

    def lambda_handler(self) -> Callable[[dict[str, Any], Any], dict[str, Any]]:
        def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
            full_name = context.client_context.custom["bedrockAgentCoreToolName"]
            return self.call(full_name.split("___", 1)[-1], event)

        return handler

    def mcp_server(self) -> Any:
        from mcp.server.mcpserver import MCPServer

        server = MCPServer(self.name)
        for tool in self.tools.values():
            server.add_tool(self._wrapper(tool), name=tool.name, description=tool.description)
        return server

    def _wrapper(self, tool: Tool) -> Callable[..., str]:
        def run(**arguments: Any) -> str:
            plain = json.loads(json.dumps(arguments, default=lambda o: o.model_dump()))
            return json.dumps(self.call(tool.name, plain))

        # The SDK derives the input schema from the signature.
        run.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
            [
                inspect.Parameter(
                    name, inspect.Parameter.KEYWORD_ONLY, annotation=field.annotation,
                    default=inspect.Parameter.empty if field.is_required() else field.get_default(call_default_factory=True),
                )
                for name, field in tool.input_model.model_fields.items()
            ],
            return_annotation=str,
        )
        run.__name__ = tool.name
        return run
