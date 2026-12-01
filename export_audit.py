"""Runs the catalogue audit and saves the result as a CSV file.

Usage:  uv run export_audit.py
Creates audit-YYYY-MM-DD.csv with one row per product, showing which of the
five details (material, size, care, heat rating, country of origin) are
missing from its description.
"""

import csv
from datetime import date

from details import DETAIL_NAMES
from server import SOURCE, STORE_URL, run_audit

filename = f"audit-{date.today().isoformat()}.csv"
rows = run_audit()

with open(filename, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig opens cleanly in Excel
    writer = csv.writer(f)
    writer.writerow(["title", "link", *DETAIL_NAMES, "missing_count", "missing_details"])
    for row in rows:
        missing = row["missing_from_description"]
        writer.writerow([
            row["title"],
            STORE_URL + row["handle"],
            *[row[name] for name in DETAIL_NAMES],
            len(missing),
            ", ".join(missing),
        ])

incomplete = sum(1 for row in rows if row["missing_from_description"])
print(f"Saved {filename}: {len(rows)} products ({incomplete} incomplete), from the {SOURCE} data")
