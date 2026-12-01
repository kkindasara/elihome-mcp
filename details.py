"""Reads product details out of the free-text descriptions.

The store data has no separate fields for material, size, care, heat rating
or country of origin. They only appear inside each product's description.
This file finds them with text patterns and always returns the exact
sentence it found, so every answer can be checked against the source.
Nothing here guesses: if a pattern finds nothing, the detail is reported
as "not in the data".
"""

import html
import re

NOT_IN_DATA = "not in the data"

# The five details the audit checks, in report order.
DETAIL_NAMES = ["material", "size", "care", "heat_rating", "country_of_origin"]

# Material name -> pattern that recognises it.
MATERIALS = {
    "silicone": r"silicone",
    "wood fiber": r"fib(?:er|re)[\s-]?wood|wood[\s-]?fib(?:er|re)|pine[\s-]leaf|leaf[\s-]pine",
    "stainless steel": r"stainless[\s-]steel",
    "steel core": r"steel core",
    "plastic": r"plastic|polypropylene",
    "rubber": r"(?<!silicone )rubber",
}

PATTERNS = {
    "material": "|".join(MATERIALS.values()),
    # A number followed by a length unit: 11", 11.5 in, 24 cm, 6mm.
    "size": r"\d\s*(?:[\"”″]|inch(?:es)?\b|in\b(?!\s*-?\s*\d)|cm\b|mm\b)",
    "care": r"dishwasher|hand[\s-]?wash",
    # A temperature: 350°F, 220°C, "600 degree".
    "heat_rating": r"\d{2,3}\s*(?:°\s*[FC]\b|degrees?\b)",
    "country_of_origin": r"[Mm]ade in (?:the )?[A-Z]|[A-Z][A-Za-z]+-made\b|[Mm]anufactured in|[Ii]mported from|[Cc]ountry of [Oo]rigin",
}

DISHWASHER_YES = r"dishwasher[\s-]?safe|in the dishwasher"
DISHWASHER_NO = r"not (?:be )?dishwasher|hand[\s-]?wash only|(?:do not|don't|never) (?:put|place|use)[^.]*dishwasher"
TEMPERATURE = r"(\d{2,3})\s*(?:°\s*([FC])\b|degrees?\b)"

# Origin patterns rely on capital letters ("made in the USA"), so that one
# pattern is case-sensitive. Everything else ignores case.
CASE_SENSITIVE = {"country_of_origin"}


def html_to_text(raw_html):
    """Turn the store's HTML description into plain text, one idea per line."""
    text = re.sub(r"<(?:br|/p|/li|/div|/h\d|/summary|/tr|/details)[^>]*>", "\n", raw_html or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def _sentences(text):
    """Split text into short pieces that are quotable as evidence."""
    pieces = []
    for line in text.split("\n"):
        for piece in re.split(r"(?<=[.!?])\s+|\s*✔\s*", line):
            piece = piece.strip(" ▾")
            if piece:
                pieces.append(piece)
    return pieces


def _find_quotes(text, detail, limit=3):
    """Return up to `limit` different sentences that mention the detail."""
    flags = 0 if detail in CASE_SENSITIVE else re.IGNORECASE
    quotes = []
    for sentence in _sentences(text):
        if re.search(PATTERNS[detail], sentence, flags):
            quote = sentence if len(sentence) <= 300 else sentence[:300] + "…"
            if quote not in quotes:
                quotes.append(quote)
        if len(quotes) == limit:
            break
    return quotes


def _other_text(product):
    """Text outside the description: title, option names and option values."""
    parts = [product.get("title") or ""]
    for option in product.get("options") or []:
        values = [v for v in option.get("values") or [] if v != "Default Title"]
        if values:
            parts.append(f"{option.get('name')}: {', '.join(values)}")
    return "\n".join(parts)


def is_physical_product(product):
    """Gift cards have no material, size, care, heat rating or origin."""
    return (product.get("product_type") or "").strip().lower() != "gift card"


def read_details(product):
    """Find the five details for one product.

    Returns a dict: detail name -> {"status", "quotes"}.
    status is one of:
      "in description"  - the description states it
      "only in title or options" - the description does not, but the title or
                          the option names do (e.g. a size in the title)
      "missing"         - not found anywhere
      "not applicable"  - gift cards
    """
    if not is_physical_product(product):
        return {name: {"status": "not applicable", "quotes": []} for name in DETAIL_NAMES}

    description = html_to_text(product.get("body_html"))
    other = _other_text(product)
    result = {}
    for name in DETAIL_NAMES:
        quotes = _find_quotes(description, name)
        if quotes:
            result[name] = {"status": "in description", "quotes": quotes}
            continue
        quotes = _find_quotes(other, name)
        status = "only in title or options" if quotes else "missing"
        result[name] = {"status": status, "quotes": quotes}
    return result


def _all_text(product):
    return html_to_text(product.get("body_html")) + "\n" + _other_text(product)


def materials_of(product):
    """List of material names mentioned for the product (may be empty)."""
    if not is_physical_product(product):
        return []
    text = _all_text(product)
    return [name for name, pattern in MATERIALS.items() if re.search(pattern, text, re.IGNORECASE)]


def dishwasher_safe(product):
    """"yes", "no" or "not in the data", based only on what the text says."""
    if not is_physical_product(product):
        return NOT_IN_DATA
    text = _all_text(product)
    if re.search(DISHWASHER_NO, text, re.IGNORECASE):
        return "no"
    if re.search(DISHWASHER_YES, text, re.IGNORECASE):
        return "yes"
    return NOT_IN_DATA


def heat_ratings(product):
    """Temperatures mentioned for the product, e.g. ["350°F"] (may be empty)."""
    if not is_physical_product(product):
        return []
    found = []
    for number, unit in re.findall(TEMPERATURE, _all_text(product), re.IGNORECASE):
        label = f"{number}°{unit.upper()}" if unit else f"{number} degrees (unit not stated)"
        if label not in found:
            found.append(label)
    return found
