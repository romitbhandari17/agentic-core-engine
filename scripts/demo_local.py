"""Run the AP match offline against the fixtures. No AWS account or model needed."""

import json

from mcp_servers.erp_zoho.tools import FIXTURES, TOOLS

for invoice in FIXTURES["invoices"].values():
    result = TOOLS.call("match_invoice", {"tenant_id": "demo", **invoice})
    print(invoice["invoice_number"], json.dumps({k: result[k] for k in ("clean_match", "discrepancies")}, indent=2))
