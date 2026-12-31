"""The official MCP SDK server and the Gateway Lambda adapter expose the same tools."""

import asyncio
import json
from types import SimpleNamespace

from mcp_servers.erp_zoho.server import lambda_handler
from mcp_servers.erp_zoho.tools import FIXTURES, TOOLS


def test_mcp_sdk_server_lists_and_runs_tools() -> None:
    server = TOOLS.mcp_server()

    async def run() -> tuple:
        tools = await server.list_tools()
        result = await server.call_tool("match_invoice", {"tenant_id": "acme", **FIXTURES["invoices"]["DP-778"]})
        return tools, result

    tools, result = asyncio.run(run())
    assert {t.name for t in tools} == set(TOOLS.tools)
    content = getattr(result, "content", result)
    assert json.loads(content[0].text)["clean_match"] is False


def test_gateway_lambda_adapter() -> None:
    context = SimpleNamespace(client_context=SimpleNamespace(
        custom={"bedrockAgentCoreToolName": "erp-zoho___get_purchase_order"}))
    assert lambda_handler({"tenant_id": "acme", "po_number": "PO-1001"}, context)["vendor_id"] == "V-100"
