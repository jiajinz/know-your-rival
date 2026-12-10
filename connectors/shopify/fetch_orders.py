"""Fetch orders for the user's own Shopify store and write raw JSON pages to a folder.

Environment:
  KYR_SHOPIFY_SHOP    the store domain, for example example-store.myshopify.com
  KYR_SHOPIFY_TOKEN   an Admin API access token for that store (never printed or written)

The output is orders.json (all pages combined, as a list) and one file per page. Convert it with
`kyr import shopify-json --json orders.json --out orders.csv`.

This connector stops at the first 401, 403, or 429 response and says so. It does not retry around it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API_VERSION = "2026-10"
PAGE_LIMIT = 250
PAGE_DELAY_SECONDS = 0.5
_NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')


class StopError(RuntimeError):
    """An access block or a configuration problem. The message never contains the token."""


def first_url(base_url: str, version: str, since: str, until: str | None) -> str:
    params = {"status": "any", "limit": str(PAGE_LIMIT), "created_at_min": since}
    if until:
        params["created_at_max"] = until
    return f"{base_url}/admin/api/{version}/orders.json?{urllib.parse.urlencode(params)}"


def fetch_page(url: str, token: str) -> tuple[list[dict], str | None]:
    request = urllib.request.Request(url, headers={"X-Shopify-Access-Token": token, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - the user's own store
            body = json.loads(response.read().decode("utf-8"))
            link = response.headers.get("Link", "")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 429):
            raise StopError(f"access stopped by the store with HTTP {exc.code}; not retried") from None
        raise StopError(f"HTTP {exc.code} from the store") from None
    orders = body.get("orders")
    if not isinstance(orders, list):
        raise StopError("the response has no orders list")
    match = _NEXT_LINK.search(link)
    return orders, (match.group(1) if match else None)


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch orders from the user's own Shopify store.")
    parser.add_argument("--since", required=True, help="created_at_min, ISO 8601 with offset.")
    parser.add_argument("--until", default=None, help="created_at_max, ISO 8601 with offset.")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--api-version", default=API_VERSION)
    parser.add_argument("--base-url", default=None, help="Override for testing. Default: https://<shop>.")
    args = parser.parse_args(argv)

    token = os.environ.get("KYR_SHOPIFY_TOKEN", "")
    shop = os.environ.get("KYR_SHOPIFY_SHOP", "")
    if not token or not shop:
        print("error: set KYR_SHOPIFY_SHOP and KYR_SHOPIFY_TOKEN in the environment", file=sys.stderr)
        return 2
    base = args.base_url or f"https://{shop}"

    args.out_dir.mkdir(parents=True, exist_ok=True)
    collected: list[dict] = []
    url: str | None = first_url(base, args.api_version, args.since, args.until)
    page = 0
    try:
        while url:
            page += 1
            orders, url = fetch_page(url, token)
            collected.extend(orders)
            (args.out_dir / f"orders_page_{page:03d}.json").write_text(json.dumps({"orders": orders}), encoding="utf-8")
            if url:
                time.sleep(PAGE_DELAY_SECONDS)
    except StopError as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return 1

    (args.out_dir / "orders.json").write_text(json.dumps(collected), encoding="utf-8")
    print(f"fetched {len(collected)} orders in {page} page(s) into {args.out_dir}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(run())
