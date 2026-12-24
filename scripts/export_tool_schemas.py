"""Regenerate mcp_servers/*/tool_schema.json, which Terraform registers on the Gateway."""

import importlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "mcp_servers"
for tools_file in root.glob("*/tools.py"):
    toolset = importlib.import_module(f"mcp_servers.{tools_file.parent.name}.tools").TOOLS
    (tools_file.parent / "tool_schema.json").write_text(json.dumps(toolset.gateway_schema(), indent=2) + "\n")
