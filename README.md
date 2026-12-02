# Elihome catalogue MCP server

An MCP server that lets Claude answer questions about the products on
[elihome.com](https://www.elihome.com), using only the store's catalogue data.

**The one strict rule:** Claude answers only from the catalogue. If a detail is
not there, the answer is "not in the data". Nothing is guessed.

## Install in three steps

You need [Claude Code](https://claude.com/claude-code) or Claude Desktop.

1. **Install uv** (it installs Python and the one library this project needs):

   ```sh
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. **Download this repository:**

   ```sh
   git clone https://github.com/kkindasara/elihome-mcp.git
   cd elihome-mcp
   ```

3. **Connect it to Claude Code** (run this inside the `elihome-mcp` folder).
   Replace the two placeholders with your Storefront API token and your shop's
   `myshopify.com` domain:

   ```sh
   claude mcp add --scope user elihome \
     -e ELIHOME_STOREFRONT_TOKEN=<your-storefront-token> \
     -e ELIHOME_SHOP_DOMAIN=<your-shop>.myshopify.com \
     -- uv run --directory "$PWD" server.py
   ```

   Check it with `claude mcp list`; you should see `elihome … ✔ Connected`.

Without the two variables the server still works, but it answers from the
saved snapshot instead of live data (see [Where the data comes from](#where-the-data-comes-from)).

### Claude Desktop (optional)

Open *Settings → Developer → Edit Config* and add this to
`claude_desktop_config.json`, with your own paths. Then quit and reopen Claude Desktop.

```json
{
  "mcpServers": {
    "elihome": {
      "command": "/full/path/to/uv",
      "args": ["run", "--directory", "/full/path/to/elihome-mcp", "server.py"],
      "env": {
        "ELIHOME_STOREFRONT_TOKEN": "<your-storefront-token>",
        "ELIHOME_SHOP_DOMAIN": "<your-shop>.myshopify.com"
      }
    }
  }
}
```

Run `which uv` to find the full path to uv.

## The four tools

| Tool | What it does | Example question |
|---|---|---|
| `search_products` | Search by keyword, price range, material, dishwasher-safe and stock | "Pick three products under 30 for a gift box." |
| `get_product` | Full details for one product: price, size, care, stock status, link | "Is this cutting board dishwasher-safe?" |
| `compare_products` | Compare 2–4 products side by side | "What's the difference between these two boards?" |
| `audit_catalogue` | Check every description for material, size, care instructions, heat rating and country of origin, and list what is missing | "Which products have incomplete descriptions?" |

## Where the data comes from

Each time the server starts, it loads the live catalogue from Shopify's
official [Storefront API](https://shopify.dev/docs/api/storefront), so prices
(with their currency) and stock are current. It reads two environment variables:

| Variable | What it is |
|---|---|
| `ELIHOME_STOREFRONT_TOKEN` | A Storefront API access token for the shop |
| `ELIHOME_SHOP_DOMAIN` | The shop's `myshopify.com` domain, e.g. `example.myshopify.com` |

If the variables are not set, or the API cannot be reached, the server uses
the saved snapshot `elihome-products-2026-12-01.json`. Every answer then warns
that prices and stock may be out of date. The snapshot has no currency.

The public `/products.json` link is no longer used: elihome.com sits behind a
Cloudflare check that blocks scripted requests, so the official API is the supported way in.

**Keep the token out of the repository.** Set it only through `claude mcp add -e`
or the Claude Desktop config, both of which live outside this folder. Never
put it in a file here.

## Export the audit as a CSV

```sh
uv run export_audit.py
```

This creates `audit-YYYY-MM-DD.csv`, with one row per product and one column
for each of the five details. `audit-2026-12-01.csv` in this repository is the
result from 1 December 2026.

## Files

| File | What it does |
|---|---|
| `server.py` | The MCP server: the four tools, their descriptions and the "answer only from the data" rule |
| `details.py` | Finds material, size, care, heat rating and country of origin in the description text, and quotes the sentence it found |
| `catalogue.py` | Loads the product data: Shopify Storefront API first, snapshot file as fallback |
| `export_audit.py` | Saves the audit as a CSV |
| `elihome-products-2026-12-01.json` | Snapshot of the catalogue, used as the fallback |
| `audit-2026-12-01.csv` | Audit result from 1 December 2026 |
| `pyproject.toml`, `uv.lock` | The project's requirements (Python 3.10+ and the `mcp` library) |

## Limits

- Details are found by wording (for example "dishwasher safe", "350°F",
  "Made in the USA"). A detail phrased in an unusual way can be reported as missing.
- For sets and bundles, a sentence may describe only one item in the set. The
  tools return the exact quote so this can be checked.
