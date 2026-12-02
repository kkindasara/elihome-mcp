"""Elihome catalogue MCP server.

Gives Claude four tools for answering questions about Elihome products:
search_products, get_product, compare_products and audit_catalogue.

Strict rule: every answer comes from the catalogue data. Anything the data
does not contain is returned as the text "not in the data".
"""

from collections import Counter

from mcp.server.mcpserver import MCPServer

from catalogue import load_catalogue
from details import (
    DETAIL_NAMES,
    NOT_IN_DATA,
    dishwasher_safe,
    heat_ratings,
    html_to_text,
    materials_of,
    read_details,
)

STORE_URL = "https://www.elihome.com/products/"

RULE = (
    "Answer ONLY from the data these tools return. If a detail is marked "
    f"'{NOT_IN_DATA}' or does not appear in the tool result, tell the user it is "
    f"'{NOT_IN_DATA}'. Never guess, estimate or fill in a product detail from "
    "general knowledge, even if it seems obvious."
)

mcp = MCPServer(
    "elihome-catalogue",
    instructions=(
        "Product catalogue for elihome.com (kitchen cutting boards and utensils). "
        "Use these tools for any question about Elihome products. " + RULE + " "
        "Material, size, care, heat rating and country of origin are read from each "
        "product's description; the tools quote the exact sentence so you can cite it. "
        "Prices are returned with their currency code (for example '19.99 USD'); always state the currency."
    ),
)

# Loaded once, when the server starts.
PRODUCTS, SOURCE = load_catalogue()
SOURCE_NOTE = (
    "live data from Shopify's Storefront API, loaded when the server started"
    if SOURCE == "live"
    else (
        "saved snapshot from 2026-12-01 (live data was not available); prices and stock "
        "may be out of date, and the snapshot does not state a currency"
    )
)


# ---------- helpers ----------

def _prices(variants):
    return [float(v["price"]) for v in variants if v.get("price") not in (None, "")]


def _currency(variants):
    """The currency code of the prices, e.g. "USD". The snapshot file has none."""
    codes = {v.get("currency") for v in variants if v.get("currency")}
    return ", ".join(sorted(codes)) if codes else NOT_IN_DATA


def _with_currency(amount, variant):
    """"19.99" -> "19.99 USD" when the data gives a currency."""
    return f"{amount} {variant['currency']}" if variant.get("currency") else amount


def _price_text(variants):
    prices = _prices(variants)
    if not prices:
        return NOT_IN_DATA
    low, high = min(prices), max(prices)
    currency = _currency(variants)
    unit = "" if currency == NOT_IN_DATA else f" {currency}"
    if low == high:
        return f"{low:.2f}{unit}"
    return f"{low:.2f} to {high:.2f}{unit} (depends on option)"


def _stock_text(variants):
    available = [bool(v.get("available")) for v in variants]
    if not available:
        return NOT_IN_DATA
    if all(available):
        return "in stock"
    if not any(available):
        return "sold out"
    return f"{sum(available)} of {len(available)} options in stock"


def _summary(product, variants=None):
    """Short view of a product, used in search results."""
    variants = product.get("variants") or [] if variants is None else variants
    return {
        "handle": product["handle"],
        "title": product["title"],
        "price": _price_text(variants),
        "currency": _currency(variants),
        "stock": _stock_text(variants),
        "materials": materials_of(product) or NOT_IN_DATA,
        "dishwasher_safe": dishwasher_safe(product),
        "link": STORE_URL + product["handle"],
    }


def _detail_view(detail):
    """Turn one read_details entry into what Claude sees."""
    if detail["status"] in ("missing", "not applicable"):
        return NOT_IN_DATA if detail["status"] == "missing" else "not applicable (gift card)"
    return {"found": detail["status"], "quotes": detail["quotes"]}


def _full(product):
    """Complete view of a product, used by get_product and compare_products."""
    details = read_details(product)
    variants = product.get("variants") or []
    options = []
    for v in variants:
        options.append({
            "option": "single option" if v.get("title") == "Default Title" else v.get("title"),
            "price": _with_currency(v["price"], v) if v.get("price") else NOT_IN_DATA,
            "compare_at_price": (
                _with_currency(v["compare_at_price"], v) if v.get("compare_at_price") else NOT_IN_DATA
            ),
            "in_stock": bool(v.get("available")),
            "sku": v.get("sku") or NOT_IN_DATA,
            "weight_grams": v.get("grams") or NOT_IN_DATA,
        })
    view = {
        "handle": product["handle"],
        "title": product["title"],
        "link": STORE_URL + product["handle"],
        "product_type": product.get("product_type") or NOT_IN_DATA,
        "tags": product.get("tags") or NOT_IN_DATA,
        "price": _price_text(variants),
        "currency": _currency(variants),
        "stock": _stock_text(variants),
        "options": options,
        "materials": materials_of(product) or NOT_IN_DATA,
        "dishwasher_safe": dishwasher_safe(product),
        "heat_rating": heat_ratings(product) or NOT_IN_DATA,
        "material_evidence": _detail_view(details["material"]),
        "size": _detail_view(details["size"]),
        "care": _detail_view(details["care"]),
        "heat_rating_evidence": _detail_view(details["heat_rating"]),
        "country_of_origin": _detail_view(details["country_of_origin"]),
        "full_description": html_to_text(product.get("body_html")) or NOT_IN_DATA,
    }
    return view


def _words(text):
    """Lower-case search words; a trailing 's' is dropped so 'boards' finds 'board'."""
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in text.lower().split()]


def _find(name):
    """Find products by handle, id or title. Returns a list of matches."""
    wanted = name.strip().lower()
    exact = [
        p for p in PRODUCTS
        if wanted in (p["handle"].lower(), str(p["id"]), p["title"].strip().lower())
    ]
    if exact:
        return exact
    words = _words(wanted.replace("-", " "))
    if not words:
        return []
    return [
        p for p in PRODUCTS
        if all(w in (p["title"] + " " + p["handle"].replace("-", " ")).lower() for w in words)
    ]


def _lookup(name):
    """Return (product, None) or (None, explanation for Claude)."""
    matches = _find(name)
    if len(matches) == 1:
        return matches[0], None
    if not matches:
        return None, {
            "error": f"No product matching '{name}' — it is {NOT_IN_DATA}.",
            "next_step": "Use search_products to find the exact product, then retry with its handle.",
        }
    return None, {
        "error": f"'{name}' matches {len(matches)} products. Ask the user which one, or retry with a handle.",
        "matches": [{"handle": p["handle"], "title": p["title"]} for p in matches[:15]],
    }


# ---------- tools ----------

@mcp.tool()
def search_products(
    keyword: str = "",
    min_price: float | None = None,
    max_price: float | None = None,
    material: str = "",
    dishwasher_safe_only: bool | None = None,
    in_stock_only: bool = False,
    limit: int = 20,
) -> dict:
    """Search the Elihome catalogue. Use this when the user describes what they
    want (e.g. "spatulas under 20", "wood fiber boards", "gift ideas") rather
    than naming one exact product, or to find a product's handle.

    All filters are optional and combine with AND. Call with no filters to list
    the whole catalogue.

    Args:
        keyword: Words that must all appear in the title, type, tags or description.
        min_price: Lowest price to include, in the store's currency.
        max_price: Highest price to include. A product matches if at least one of
            its options is in the price range.
        material: e.g. "silicone", "wood fiber", "stainless steel", "rubber".
        dishwasher_safe_only: True = only products whose text says they are
            dishwasher-safe. False = only products whose text says they are not.
            Products that do not mention it are excluded either way.
        in_stock_only: True = only options that are currently available.
        limit: Maximum number of results to return.

    Answer only from the results. A field showing "not in the data" must be
    reported as not in the data, never guessed.
    """
    words = _words(keyword)
    material_wanted = material.strip().lower().replace("fibre", "fiber").replace("fiberwood", "wood fiber")
    results = []
    for product in PRODUCTS:
        variants = product.get("variants") or []
        if in_stock_only:
            variants = [v for v in variants if v.get("available")]
        if min_price is not None:
            variants = [v for v in variants if v.get("price") and float(v["price"]) >= min_price]
        if max_price is not None:
            variants = [v for v in variants if v.get("price") and float(v["price"]) <= max_price]
        if not variants:
            continue

        if words:
            haystack = " ".join([
                product["title"],
                product.get("product_type") or "",
                " ".join(product.get("tags") or []),
                html_to_text(product.get("body_html")),
            ]).lower()
            if not all(w in haystack for w in words):
                continue

        if material_wanted:
            found = materials_of(product)
            if not any(material_wanted in m or m in material_wanted for m in found):
                continue

        if dishwasher_safe_only is not None:
            if dishwasher_safe(product) != ("yes" if dishwasher_safe_only else "no"):
                continue

        in_title = all(w in product["title"].lower() for w in words) if words else False
        results.append((not in_title, min(_prices(variants)), _summary(product, variants)))

    # Title matches first, then cheapest first.
    results.sort(key=lambda r: (r[0], r[1]))
    return {
        "total_matches": len(results),
        "showing": min(len(results), limit),
        "note": "Price and stock cover only the options that passed the filters.",
        "dishwasher_note": (
            f"{sum(1 for p in PRODUCTS if dishwasher_safe(p) == NOT_IN_DATA)} products do not "
            "mention dishwasher use at all; they are excluded from this filter, which does "
            "not mean they are or are not dishwasher-safe."
        ) if dishwasher_safe_only is not None else "dishwasher filter not used",
        "data_source": SOURCE_NOTE,
        "rule": RULE,
        "results": [r[2] for r in results[:limit]],
    }


@mcp.tool()
def get_product(product: str) -> dict:
    """Get full details for ONE Elihome product: price, options, stock status,
    size, material, care (including dishwasher-safe), heat rating, country of
    origin, the store link and the full description text.

    Use this to answer a specific question about a named product, for example
    "is this cutting board dishwasher-safe?" or "how big is the classic turner?".

    Args:
        product: The product handle (best), its exact title, or a few words
            from the title. If the words match several products, the tool
            returns the list so you can ask the user which one they mean.

    Answer only from the result. Each detail includes the exact quote from the
    description. If a detail shows "not in the data", say exactly that — do not
    infer it from the material, from similar products or from general knowledge.
    If the answer is not in the detail fields, check full_description; if it is
    not there either, it is not in the data.
    """
    found, problem = _lookup(product)
    if problem:
        return problem
    return {"data_source": SOURCE_NOTE, "rule": RULE, "product": _full(found)}


@mcp.tool()
def compare_products(products: list[str]) -> dict:
    """Compare 2 to 4 Elihome products side by side: price, stock, options,
    material, size, care, dishwasher-safe, heat rating, country of origin and
    the full description text of each product.

    Use this when the user asks for the difference between products or which
    of several to choose.

    Args:
        products: 2 to 4 product handles, exact titles, or words from titles.

    Compare only what the result contains. Some details have no field of their
    own (for example warranty, certifications or special features): before
    answering "not in the data" for any detail, check each product's
    full_description. Only if it is not there either is it not in the data.
    Where one product states a detail and another does not, say so rather than
    assuming they are the same.
    """
    if not 2 <= len(products) <= 4:
        return {"error": f"compare_products needs 2 to 4 products; got {len(products)}."}
    compared, problems = [], []
    for name in products:
        found, problem = _lookup(name)
        if problem:
            problems.append(problem)
        else:
            compared.append(_full(found))
    if problems:
        return {"error": "Some products could not be identified; nothing was compared.", "problems": problems}

    differences = []
    for field in ("price", "stock", "materials", "dishwasher_safe", "heat_rating", "product_type"):
        values = [str(p[field]) for p in compared]
        if len(set(values)) > 1:
            differences.append(field)
    return {
        "data_source": SOURCE_NOTE,
        "rule": RULE,
        "fields_that_differ": differences,
        "note": (
            "Size and country of origin are given as quotes; read them to compare. "
            "Details without their own field, such as warranty, are in full_description."
        ),
        "products": compared,
    }


def run_audit():
    """Check every product for the five details. Used by the tool and the CSV export."""
    rows = []
    for product in PRODUCTS:
        details = read_details(product)
        row = {"handle": product["handle"], "title": product["title"]}
        for name in DETAIL_NAMES:
            row[name] = details[name]["status"]
        row["missing_from_description"] = [
            name for name in DETAIL_NAMES
            if details[name]["status"] in ("missing", "only in title or options")
        ]
        rows.append(row)
    return rows


@mcp.tool()
def audit_catalogue(only_incomplete: bool = True) -> dict:
    """Audit every product description for five details: material, size, care
    instructions, heat rating and country of origin. Lists what each product
    is missing.

    Use this for catalogue-quality questions such as "which products have
    incomplete descriptions?" or "which products don't state where they are made?".

    Args:
        only_incomplete: True (default) lists only products missing at least
            one detail. False lists all products.

    Each detail has one of these statuses:
      "in description" – the description states it.
      "only in title or options" – missing from the description, but the title
          or option names state it (common for sizes).
      "missing" – not stated anywhere in the data.
      "not applicable" – gift cards.

    The result includes ready-made counts: per detail, and per combination of
    missing details (e.g. how many products are missing only the country of
    origin). Quote those counts; do not count the product list yourself.

    The check looks for wording in the text (e.g. "dishwasher", "350°F",
    "made in the USA"). Report the results as they are; do not fill in the
    missing details yourself.
    """
    rows = run_audit()
    incomplete = [r for r in rows if r["missing_from_description"]]
    missing_counts = {
        name: sum(1 for r in rows if name in r["missing_from_description"]) for name in DETAIL_NAMES
    }
    # Ready-made counts per combination, e.g. "missing only country_of_origin: 39",
    # so Claude never has to count a long list itself.
    combinations = Counter(tuple(r["missing_from_description"]) for r in incomplete)
    groups = [
        {"missing_exactly": list(combo), "product_count": count}
        for combo, count in combinations.most_common()
    ]
    return {
        "data_source": SOURCE_NOTE,
        "rule": RULE,
        "products_checked": len(rows),
        "products_complete": len(rows) - len(incomplete),
        "products_incomplete": len(incomplete),
        "products_missing_each_detail": missing_counts,
        "products_by_what_is_missing": groups,
        "counting_note": "Use the counts above as given; do not recount the product list.",
        "products": incomplete if only_incomplete else rows,
    }


if __name__ == "__main__":
    mcp.run()
