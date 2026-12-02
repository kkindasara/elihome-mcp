"""Loads the Elihome product catalogue.

Tries Shopify's official Storefront API first, so prices and stock are
current. If that fails for any reason (including a missing token), it falls
back to the saved snapshot file.

The API needs two environment variables, set outside this project:
  ELIHOME_STOREFRONT_TOKEN  the Storefront API access token
  ELIHOME_SHOP_DOMAIN       the shop's myshopify.com domain
The token is only ever read from the environment. It is never written to a
file, printed or logged.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path

# Current stable Storefront API version (checked against shopify.dev on 2026-12-02).
API_VERSION = "2026-10"
TOKEN_VARIABLE = "ELIHOME_STOREFRONT_TOKEN"
DOMAIN_VARIABLE = "ELIHOME_SHOP_DOMAIN"

BACKUP_FILE = Path(__file__).parent / "elihome-products-2026-12-01.json"
TIMEOUT_SECONDS = 15
PRODUCTS_PER_PAGE = 250  # the most Shopify returns per request
VARIANTS_PER_PAGE = 100
SMALLEST_PAGE = 10

VARIANT_FIELDS = """
        nodes {
          title
          sku
          availableForSale
          price { amount currencyCode }
          compareAtPrice { amount }
          weight
          weightUnit
        }
        pageInfo { hasNextPage endCursor }
"""

PRODUCTS_QUERY = """
query Products($first: Int!, $after: String, $variants: Int!) {
  products(first: $first, after: $after, sortKey: ID) {
    nodes {
      id
      handle
      title
      productType
      tags
      descriptionHtml
      options { name optionValues { name } }
      variants(first: $variants) {%s}
    }
    pageInfo { hasNextPage endCursor }
  }
}
""" % VARIANT_FIELDS

# Only used for a product with more variants than fit in one page.
MORE_VARIANTS_QUERY = """
query MoreVariants($id: ID!, $after: String, $variants: Int!) {
  product(id: $id) {
    variants(first: $variants, after: $after) {%s}
  }
}
""" % VARIANT_FIELDS

GRAMS_PER_UNIT = {"GRAMS": 1, "KILOGRAMS": 1000, "OUNCES": 28.349523125, "POUNDS": 453.59237}


class TooComplex(Exception):
    """Shopify refused the query as too large; retry with a smaller page."""


def _extract_products(data):
    """Return the product list, or raise if the data is not a usable catalogue."""
    products = data.get("products") if isinstance(data, dict) else None
    if not isinstance(products, list) or not products:
        raise ValueError("no products found in the data")
    return products


def _settings():
    """Read the token and shop domain from the environment, or raise."""
    token = os.environ.get(TOKEN_VARIABLE, "").strip()
    domain = os.environ.get(DOMAIN_VARIABLE, "").strip().lower()
    missing = [name for name, value in ((TOKEN_VARIABLE, token), (DOMAIN_VARIABLE, domain)) if not value]
    if missing:
        raise RuntimeError(f"{' and '.join(missing)} not set")
    # Accept "elihome", "elihome.myshopify.com" or "https://elihome.myshopify.com/".
    domain = re.sub(r"^https?://", "", domain).strip("/")
    if "." not in domain:
        domain += ".myshopify.com"
    # The token must only ever be sent to Shopify.
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", domain):
        raise RuntimeError(f"{DOMAIN_VARIABLE} must be a myshopify.com domain, e.g. example.myshopify.com")
    return token, domain


def _post(query, variables, token, domain):
    """Send one GraphQL request to the Storefront API and return its "data"."""
    request = urllib.request.Request(
        f"https://{domain}/api/{API_VERSION}/graphql.json",
        data=json.dumps({"query": query, "variables": variables}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Shopify-Storefront-Access-Token": token,
            "User-Agent": "elihome-mcp",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            body = json.load(response)
    except urllib.error.HTTPError as error:
        # Keep the message short and free of request details (the token is in the headers).
        raise RuntimeError(f"Storefront API answered HTTP {error.code}") from None

    errors = body.get("errors")
    if errors:
        if isinstance(errors, list):
            codes = [(e.get("extensions") or {}).get("code") for e in errors if isinstance(e, dict)]
            if "MAX_COMPLEXITY_EXCEEDED" in codes:
                raise TooComplex()
            messages = "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errors)
        else:
            messages = str(errors)
        raise RuntimeError(f"Storefront API error: {messages[:300]}")
    if not isinstance(body.get("data"), dict):
        raise RuntimeError("Storefront API returned no data")
    return body["data"]


def _convert_variant(variant):
    """Storefront API variant -> the shape the rest of the code uses."""
    weight = variant.get("weight")
    unit = GRAMS_PER_UNIT.get(variant.get("weightUnit"))
    compare = variant.get("compareAtPrice")
    return {
        "title": variant.get("title"),
        "sku": variant.get("sku"),
        "available": bool(variant.get("availableForSale")),
        "price": f"{Decimal(variant['price']['amount']):.2f}",
        "currency": variant["price"].get("currencyCode"),
        "compare_at_price": f"{Decimal(compare['amount']):.2f}" if compare else None,
        "grams": round(weight * unit) if weight and unit else 0,
    }


def _convert_product(node, variants):
    """Storefront API product -> the shape the rest of the code uses."""
    return {
        # "gid://shopify/Product/123" -> 123, as in the snapshot file
        "id": int(node["id"].rsplit("/", 1)[-1]) if node["id"].rsplit("/", 1)[-1].isdigit() else node["id"],
        "handle": node["handle"],
        "title": node["title"],
        "product_type": node.get("productType") or "",
        "tags": node.get("tags") or [],
        "body_html": node.get("descriptionHtml") or "",
        "options": [
            {"name": option.get("name"), "values": [v.get("name") for v in option.get("optionValues") or []]}
            for option in node.get("options") or []
        ],
        "variants": [_convert_variant(v) for v in variants],
    }


def _all_variants(node, token, domain):
    """Return every variant of a product, fetching extra pages if it has many."""
    connection = node["variants"]
    variants = list(connection["nodes"])
    while connection["pageInfo"]["hasNextPage"]:
        data = _post(
            MORE_VARIANTS_QUERY,
            {"id": node["id"], "after": connection["pageInfo"]["endCursor"], "variants": VARIANTS_PER_PAGE},
            token, domain,
        )
        connection = data["product"]["variants"]
        variants.extend(connection["nodes"])
    return variants


def _load_live():
    """Fetch every product from the Storefront API, page by page."""
    token, domain = _settings()
    products, cursor, page_size = [], None, PRODUCTS_PER_PAGE
    while True:
        try:
            data = _post(
                PRODUCTS_QUERY,
                {"first": page_size, "after": cursor, "variants": VARIANTS_PER_PAGE},
                token, domain,
            )
        except TooComplex:
            if page_size <= SMALLEST_PAGE:
                raise RuntimeError("Storefront API refused the query as too complex") from None
            page_size = max(SMALLEST_PAGE, page_size // 2)
            continue
        page = data["products"]
        for node in page["nodes"]:
            products.append(_convert_product(node, _all_variants(node, token, domain)))
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    return _extract_products({"products": products})


def _load_backup():
    with open(BACKUP_FILE, encoding="utf-8") as f:
        return _extract_products(json.load(f))


def load_catalogue():
    """Return (products, source).

    source is "live" or "backup", so the server can tell Claude how fresh
    the data is.
    """
    try:
        return _load_live(), "live"
    except Exception as error:
        # Print to stderr: an MCP server's stdout is reserved for protocol messages.
        print(f"Live catalogue failed ({error}); using {BACKUP_FILE.name}", file=sys.stderr)
        return _load_backup(), "backup"


if __name__ == "__main__":
    products, source = load_catalogue()
    print(f"Loaded {len(products)} products from the {source} source")
