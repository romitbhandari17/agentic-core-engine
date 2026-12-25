"""Live Zoho access: Books for orders, vendors and bills; Inventory for goods receipts.

Secrets (client id, client secret, refresh token) come from Secrets Manager; the rest from the environment.
Every method returns the same shapes as fixtures.json, so the matching logic does not change.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

# Zoho keeps each account in one data centre.
DOMAINS = {"in": "in", "com": "com", "eu": "eu", "com.au": "com.au", "jp": "jp"}
TIMEOUT = 8  # seconds per request


class ZohoError(ValueError):
    """Returned to the agent as a tool error."""


def _http(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read())
        except ValueError:
            return error.code, {}
    except (OSError, ValueError) as error:
        raise ZohoError(f"could not reach Zoho: {type(error).__name__}") from None


def _secret() -> dict[str, str]:
    import boto3

    arn = os.environ.get("ZOHO_SECRET_ARN")
    if not arn:
        raise ZohoError("ZOHO_SECRET_ARN is not set")
    value = boto3.client("secretsmanager").get_secret_value(SecretId=arn)["SecretString"]
    return json.loads(value)


class ZohoClient:
    def __init__(self, organization_id: str, region: str, secret: Any = _secret, http: Any = _http) -> None:
        if not organization_id:
            raise ZohoError("ZOHO_ORGANIZATION_ID is not set")
        if region not in DOMAINS:
            raise ZohoError(f"ZOHO_REGION must be one of {', '.join(DOMAINS)}")
        self._organization_id = organization_id
        self._accounts = f"https://accounts.zoho.{DOMAINS[region]}"
        self._api = f"https://www.zohoapis.{DOMAINS[region]}"
        self._secret = secret
        self._http = http
        self._token = ""
        self._expires = 0.0

    # Access tokens last an hour and Zoho limits how often they are issued, so cache them.
    def _access_token(self) -> str:
        if time.time() < self._expires:
            return self._token
        keys = self._secret()
        try:
            form = {k: keys[k] for k in ("client_id", "client_secret", "refresh_token")}
        except KeyError as missing:
            raise ZohoError(f"Zoho secret is missing {missing}") from None
        body = urllib.parse.urlencode({**form, "grant_type": "refresh_token"}).encode()
        _, data = self._http("POST", f"{self._accounts}/oauth/v2/token",
                             {"Content-Type": "application/x-www-form-urlencoded"}, body)
        if "access_token" not in data:
            raise ZohoError(f"Zoho sign-in failed: {data.get('error', 'no access token')}")
        self._token = data["access_token"]
        self._expires = time.time() + int(data.get("expires_in", 3600)) - 60
        return self._token

    def _request(self, method: str, path: str, params: dict[str, Any] | None = None,
                 payload: dict[str, Any] | None = None) -> dict[str, Any]:
        query = urllib.parse.urlencode({**(params or {}), "organization_id": self._organization_id})
        body = None if payload is None else json.dumps(payload).encode()
        for attempt in (1, 2):
            headers = {"Authorization": f"Zoho-oauthtoken {self._access_token()}", "Content-Type": "application/json"}
            status, data = self._http(method, f"{self._api}{path}?{query}", headers, body)
            if status == 401 and attempt == 1:
                self._expires = 0.0  # token revoked or expired early
                continue
            break
        if status >= 300 or data.get("code", 0) != 0:
            raise ZohoError(f"Zoho {method} {path} failed ({status}): {data.get('message', 'no message')}")
        return data

    def _find(self, path: str, key: str, params: dict[str, Any], match: Any) -> dict[str, Any] | None:
        """Page through a list and compare locally, in case Zoho ignores a filter."""
        for page in range(1, 11):
            data = self._request("GET", path, {**params, "page": page, "per_page": 200})
            found = next((row for row in data.get(key, []) if match(row)), None)
            if found or not data.get("page_context", {}).get("has_more_page"):
                return found
        raise ZohoError(f"too many records to search in {path}")

    def _raw_order(self, po_number: str) -> dict[str, Any] | None:
        row = self._find("/books/v3/purchaseorders", "purchaseorders", {"purchaseorder_number": po_number},
                         lambda r: r.get("purchaseorder_number") == po_number)
        if not row:
            return None
        order = self._request("GET", f"/books/v3/purchaseorders/{row['purchaseorder_id']}")["purchaseorder"]
        if order.get("status") in ("draft", "cancelled"):
            raise ZohoError(f"purchase order {po_number} is {order['status']}")
        # The match compares pre-tax unit prices, so refuse orders it would misread.
        if order.get("is_inclusive_tax") or float(order.get("discount_amount") or 0):
            raise ZohoError(f"purchase order {po_number} uses tax-inclusive prices or a discount; review manually")
        for line in order["line_items"]:
            if not line.get("sku") and line.get("item_id"):
                line["sku"] = self._request("GET", f"/books/v3/items/{line['item_id']}")["item"].get("sku")
            if not line.get("sku"):
                raise ZohoError(f"purchase order {po_number} has a line without a SKU")
        return order

    def purchase_order(self, po_number: str) -> dict[str, Any] | None:
        order = self._raw_order(po_number)
        if not order:
            return None
        lines: dict[str, dict[str, Any]] = {}
        for item in order["line_items"]:
            line = {"sku": item["sku"], "description": item.get("name", ""), "quantity": float(item["quantity"]),
                    "unit_price": float(item["rate"]), "tax_rate_pct": float(item.get("tax_percentage") or 0)}
            seen = lines.get(item["sku"])
            if seen:
                if (seen["unit_price"], seen["tax_rate_pct"]) != (line["unit_price"], line["tax_rate_pct"]):
                    raise ZohoError(f"purchase order {po_number} lists {item['sku']} at two prices or tax rates")
                seen["quantity"] += line["quantity"]
            else:
                lines[item["sku"]] = line
        # Books has no freight field on orders, so it is read from a custom field. Missing means none agreed.
        label = os.getenv("ZOHO_FREIGHT_FIELD", "Freight")
        freight = next((f.get("value") for f in order.get("custom_fields", []) if f.get("label") == label), 0)
        rates = {line["tax_rate_pct"] for line in lines.values()}
        return {"po_number": po_number, "vendor_id": str(order["vendor_id"]), "currency": order.get("currency_code"),
                "tax_rate_pct": rates.pop() if len(rates) == 1 else 0.0,
                "freight": float(freight or 0), "lines": list(lines.values())}

    def goods_receipts(self, po_number: str) -> list[dict[str, Any]]:
        row = self._find("/inventory/v1/purchaseorders", "purchaseorders", {"purchaseorder_number": po_number},
                         lambda r: r.get("purchaseorder_number") == po_number)
        if not row:
            return []
        order = self._request("GET", f"/inventory/v1/purchaseorders/{row['purchaseorder_id']}")["purchaseorder"]
        skus = {line["item_id"]: line["sku"] for line in (self._raw_order(po_number) or {}).get("line_items", [])}
        receipts = []
        for receipt in order.get("purchasereceives", []):
            lines = []
            for line in receipt.get("line_items", []):
                if line.get("item_id") not in skus:
                    raise ZohoError(f"receipt {receipt.get('receive_number')} has an item that is not on {po_number}")
                lines.append({"sku": skus[line["item_id"]], "quantity": float(line["quantity"])})
            receipts.append({"grn_number": receipt.get("receive_number"), "lines": lines})
        return receipts

    def vendor(self, vendor_id: str) -> dict[str, Any] | None:
        if not vendor_id.isdigit():  # Zoho ids are numeric; never put other text into a URL path
            return None
        contact = self._request("GET", f"/books/v3/contacts/{vendor_id}")["contact"]
        people = sorted(contact.get("contact_persons", []), key=lambda p: not p.get("is_primary_contact"))
        email = next((p["email"] for p in people if p.get("email")), contact.get("email", ""))
        return {"vendor_id": vendor_id, "name": contact.get("contact_name", ""),
                "gstin": contact.get("gst_no", ""), "email": email}

    def find_bill(self, vendor_id: str, invoice_number: str) -> dict[str, Any] | None:
        wanted = invoice_number.strip().upper()
        return self._find("/books/v3/bills", "bills", {"vendor_id": vendor_id, "bill_number": invoice_number.strip()},
                          lambda r: str(r.get("vendor_id")) == vendor_id
                          and str(r.get("bill_number", "")).strip().upper() == wanted)

    def create_bill(self, invoice_number: str, po_number: str, lines: list[dict[str, Any]],
                    freight: float) -> dict[str, Any]:
        """Creates a real bill. Zoho documents no draft option, so its status is Zoho's default."""
        order = self._raw_order(po_number)
        if not order:
            raise ZohoError(f"purchase order {po_number} not found")
        ordered = {item["sku"]: item for item in order["line_items"]}
        items = []
        for line in lines:
            item = ordered.get(line["sku"])
            if not item:
                raise ZohoError(f"{line['sku']} is not on {po_number}")
            entry = {"purchaseorder_item_id": item["line_item_id"], "item_id": item["item_id"],
                     "account_id": item.get("account_id"), "tax_id": item.get("tax_id"),
                     "quantity": line["quantity"], "rate": line["unit_price"]}
            items.append({k: v for k, v in entry.items() if v})
        payload: dict[str, Any] = {
            "vendor_id": order["vendor_id"], "bill_number": invoice_number.strip(),
            "date": datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat(),
            "purchaseorder_ids": [order["purchaseorder_id"]], "line_items": items,
        }
        if freight:
            payload |= {"adjustment": freight, "adjustment_description": "Freight"}
        return self._request("POST", "/books/v3/bills", payload=payload)["bill"]
