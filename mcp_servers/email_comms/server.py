"""`python -m mcp_servers.email_comms.server` runs over stdio; lambda_handler serves AgentCore Gateway."""

from mcp_servers.email_comms.tools import TOOLS

lambda_handler = TOOLS.lambda_handler()

if __name__ == "__main__":
    TOOLS.mcp_server().run("stdio")
