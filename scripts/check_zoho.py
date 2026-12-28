"""Read-only check of the sample data in Zoho: python -m scripts.check_zoho --org <organization_id>"""

import argparse
import json
from pathlib import Path

from mcp_servers.erp_zoho.zoho import DOMAINS, ZohoClient, ZohoError

parser = argparse.ArgumentParser()
parser.add_argument("--org", required=True)
parser.add_argument("--region", default="in", choices=DOMAINS)
args = parser.parse_args()

keys = json.loads((Path(__file__).resolve().parents[1] / ".env.zoho").read_text())
zoho = ZohoClient(args.org, args.region, secret=lambda: keys)
orders = zoho._request("GET", "/books/v3/purchaseorders", {"per_page": 50}).get("purchaseorders", [])
if not orders:
    raise SystemExit("No purchase orders found. Check the organization id.")

for row in orders:
    number = row["purchaseorder_number"]
    print(f"\n{number} ({row.get('status')})")
    try:
        order = zoho.purchase_order(number)
        vendor = zoho.vendor(order["vendor_id"])
        receipts = zoho.goods_receipts(number)
    except ZohoError as error:
        print(f"  PROBLEM: {error}")
        continue
    print(f"  vendor: {vendor['name']}  GSTIN: {vendor['gstin'] or 'MISSING'}  email: {vendor['email'] or 'MISSING'}")
    print(f"  freight: {order['freight']}")
    for line in order["lines"]:
        received = sum(x["quantity"] for r in receipts for x in r["lines"] if x["sku"] == line["sku"])
        print(f"  {line['sku']}: ordered {line['quantity']:g} at {line['unit_price']:g}, "
              f"tax {line['tax_rate_pct']:g}%, received {received:g}")
