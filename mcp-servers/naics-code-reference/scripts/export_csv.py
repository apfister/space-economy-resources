"""Export the bundled NAICS snapshot to CSV for spreadsheet and BI users.

The JSON snapshot stays the single source of truth; this file is generated from it.

Usage:
    uv run python scripts/export_csv.py [--check]

--check exits 1 if the committed CSV differs from a fresh export.
"""
import argparse
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "src/naics_code_reference/data/combined_sheet.json"
CSV_PATH = ROOT / "data/space-economy-naics-codes.csv"
EXTRA = ["range_start", "range_end"]


def cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, list):
        return "; ".join(value)
    return str(value)


def render(snapshot: dict) -> bytes:
    header = list(snapshot["columns"].values()) + EXTRA
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for rec in snapshot["records"]:
        writer.writerow([cell(rec.get(key)) for key in header])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def write_csv(snapshot: dict) -> Path:
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    CSV_PATH.write_bytes(render(snapshot))
    return CSV_PATH


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if the committed CSV is stale")
    args = ap.parse_args()
    snapshot = json.loads(SNAPSHOT.read_text())
    if args.check:
        if not CSV_PATH.is_file() or CSV_PATH.read_bytes() != render(snapshot):
            print(f"STALE: {CSV_PATH.name} differs from {SNAPSHOT.name}; run scripts/export_csv.py", file=sys.stderr)
            return 1
        print(f"OK: {CSV_PATH.name} matches the snapshot ({len(snapshot['records'])} records)")
        return 0
    print(f"wrote {write_csv(snapshot)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
