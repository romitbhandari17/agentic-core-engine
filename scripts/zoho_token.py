"""Exchange a Zoho Self Client code for a refresh token and save it to .env.zoho (ignored by git)."""

import argparse
import json
import os
import urllib.parse
import urllib.request
from getpass import getpass
from pathlib import Path

from mcp_servers.erp_zoho.zoho import DOMAINS

parser = argparse.ArgumentParser()
parser.add_argument("--region", default="in", choices=DOMAINS)
args = parser.parse_args()

# Prompted, so none of these end up in shell history.
form = {"client_id": input("Client ID: ").strip(), "client_secret": getpass("Client secret: ").strip()}
code = getpass("Generated code: ").strip()
body = urllib.parse.urlencode({**form, "code": code, "grant_type": "authorization_code"}).encode()
url = f"https://accounts.zoho.{DOMAINS[args.region]}/oauth/v2/token"
with urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=15) as response:
    data = json.load(response)
if "refresh_token" not in data:
    raise SystemExit(f"Zoho refused: {data.get('error', 'no refresh token')}. Generate a new code and retry.")

path = Path(__file__).resolve().parents[1] / ".env.zoho"
with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
    json.dump({**form, "refresh_token": data["refresh_token"]}, handle)
print(f"Saved {path}")
