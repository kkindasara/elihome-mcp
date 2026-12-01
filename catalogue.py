"""Loads the Elihome product catalogue.

Tries the live store link first so prices and stock are current.
If that fails for any reason, falls back to the saved snapshot file.
"""

import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

LIVE_URL = "https://www.elihome.com/products.json?limit=250"
BACKUP_FILE = Path(__file__).parent / "elihome-products-2026-12-01.json"
TIMEOUT_SECONDS = 10
# The store rejects requests made by Python's own download code ("429 Too
# Many Requests"), even with identical headers, but accepts the same request
# from curl with a browser-style User-Agent. So the live load uses curl, which
# is built into macOS, Windows 10+ and Linux. If curl is missing or fails,
# Python's downloader is tried, and after that the backup file.
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"


def _extract_products(data):
    """Return the product list, or raise if the data is not a usable catalogue."""
    products = data.get("products") if isinstance(data, dict) else None
    if not isinstance(products, list) or not products:
        raise ValueError("no products found in the data")
    return products


def _load_live_with_curl():
    curl = shutil.which("curl")
    if not curl:
        raise RuntimeError("curl is not installed")
    result = subprocess.run(
        [curl, "--silent", "--fail", "--http1.1", "--max-time", str(TIMEOUT_SECONDS),
         "--user-agent", USER_AGENT, LIVE_URL],
        capture_output=True,
        stdin=subprocess.DEVNULL,  # never let curl touch the MCP protocol stream
    )
    if result.returncode != 0:
        raise RuntimeError(f"curl failed with exit code {result.returncode}")
    return _extract_products(json.loads(result.stdout))


def _load_live_with_python():
    request = urllib.request.Request(LIVE_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return _extract_products(json.load(response))


def _load_live():
    try:
        return _load_live_with_curl()
    except Exception as error:
        print(f"Live load with curl failed ({error}); trying Python", file=sys.stderr)
        return _load_live_with_python()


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
