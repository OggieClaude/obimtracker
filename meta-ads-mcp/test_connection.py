"""Brzi test veze sa Meta Graph API-jem.

Pokreni:  python test_connection.py
Ekvivalent curl testu:
  curl "https://graph.facebook.com/v23.0/me/adaccounts?fields=name,account_id&access_token=MOJ_TOKEN"
"""

import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

token = os.environ.get("META_ACCESS_TOKEN")
version = os.environ.get("GRAPH_API_VERSION", "v23.0")

if not token:
    print("GRESKA: META_ACCESS_TOKEN nije postavljen u .env fajlu.")
    sys.exit(1)

resp = httpx.get(
    f"https://graph.facebook.com/{version}/me/adaccounts",
    params={"fields": "name,account_id", "access_token": token},
    timeout=30.0,
)

data = resp.json()
if resp.status_code != 200:
    err = data.get("error", {})
    print(f"GRESKA (HTTP {resp.status_code}): {err.get('message', resp.text)}")
    sys.exit(1)

accounts = data.get("data", [])
print(f"OK — token radi. Pronadjeno ad accounta: {len(accounts)}")
for acc in accounts:
    print(f"  - {acc.get('name')}  (account_id: {acc.get('account_id')})")
