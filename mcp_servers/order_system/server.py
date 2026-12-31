"""`python -m mcp_servers.order_system.server` runs over stdio; lambda_handler serves AgentCore Gateway."""

from mcp_servers.order_system.tools import TOOLS

lambda_handler = TOOLS.lambda_handler()

if __name__ == "__main__":
    TOOLS.mcp_server().run("stdio")
