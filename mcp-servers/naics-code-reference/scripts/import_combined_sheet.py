"""Import the "Combined Sheet" of the space-economy NAICS workbook into the bundled JSON snapshot.

Usage:
    uv run python scripts/import_combined_sheet.py --workbook PATH [--check]

--check compares the workbook against the committed snapshot and exits 1 on drift.

Sheet names that identify people ("<Name>s Sheet") are replaced with neutral labels ("Source sheet N", numbered
by first appearance), the names are removed from the sheet note, and the workbook's location is never recorded.
The import fails if a removed name still appears in any record. Writing the snapshot also regenerates the CSV.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

import openpyxl

import export_csv

SHEET = "Combined Sheet"
OUT = Path(__file__).resolve().parents[1] / "src/naics_code_reference/data/combined_sheet.json"

COLUMNS = {
    "Code": "code",
    "Industry title": "title",
    "Code level": "code_level",
    "Parent code": "parent_code",
    "Score": "score",
    "Basket": "basket",
    "Segment": "segment",
    "Relevance": "relevance",
    "Rationale": "rationale",
    "Caveat": "caveat",
    "Example companies / anchors": "example_companies",
    "Subcode meaning": "subcode_meaning",
    "Original Sub/Parent": "original_sub_parent",
    "Review notes": "review_notes",
    "Source sheets": "source_sheets",
    "Anchor status": "anchor_status",
    "NAICS vintage": "naics_vintage",
    "Basket version": "basket_version",
    "Review date": "review_date",
    "Source URL": "source_url",
    "Selected": "selected",
}
LEVELS = {"6-digit code", "8-digit extension", "Code range"}
RANGE_RE = re.compile(r"^(\d{8})\s*[–-]\s*(\d{2})$")
PERSONAL_SHEET_RE = re.compile(r"^([A-Z][a-z]+)s Sheet$")


def text(value):
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat()
    s = str(value).strip()
    return s or None


def normalize(raw: dict) -> dict:
    rec = {key: raw[col] for col, key in COLUMNS.items()}
    code = text(rec["code"])
    rec["code"] = code
    if rec["code_level"] not in LEVELS:
        raise ValueError(f"{code}: unexpected code level {rec['code_level']!r}")
    if rec["code_level"] == "Code range":
        m = RANGE_RE.match(code)
        if not m:
            raise ValueError(f"unparseable code range {code!r}")
        start = m.group(1)
        rec["range_start"], rec["range_end"] = start, start[:6] + m.group(2)
    elif not code.isdigit() or len(code) != (6 if rec["code_level"] == "6-digit code" else 8):
        raise ValueError(f"{code}: does not match level {rec['code_level']!r}")
    rec["parent_code"] = text(rec["parent_code"])
    for key in ("title", "basket", "segment", "relevance", "rationale", "caveat", "example_companies",
                "subcode_meaning", "original_sub_parent", "review_notes", "anchor_status",
                "basket_version", "review_date", "source_url"):
        rec[key] = text(rec[key])
    rec["source_sheets"] = [s.strip() for s in (text(rec["source_sheets"]) or "").split(";") if s.strip()]
    rec["score"] = int(rec["score"]) if rec["score"] is not None else None
    rec["naics_vintage"] = int(rec["naics_vintage"]) if rec["naics_vintage"] is not None else None
    if rec["selected"] is not None and not isinstance(rec["selected"], bool):
        raise ValueError(f"{code}: Selected must be TRUE/FALSE, got {rec['selected']!r}")
    return rec


def read_workbook(path: Path) -> dict:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    if SHEET not in wb.sheetnames:
        raise ValueError(f"sheet {SHEET!r} not found; sheets: {wb.sheetnames}")
    rows = list(wb[SHEET].iter_rows(values_only=True))
    header_idx = next((i for i, r in enumerate(rows) if r and r[0] == "Code"), None)
    if header_idx is None:
        raise ValueError("header row starting with 'Code' not found")
    header = [text(c) for c in rows[header_idx]]
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        raise ValueError(f"missing expected columns: {missing}")
    preamble = [text(r[0]) for r in rows[:header_idx] if r and text(r[0])]
    records = []
    for r in rows[header_idx + 1:]:
        if not r or r[0] is None:
            continue
        records.append(normalize(dict(zip(header, r))))
    codes = [rec["code"] for rec in records]
    dupes = sorted({c for c in codes if codes.count(c) > 1})
    if dupes:
        raise ValueError(f"duplicate codes: {dupes}")
    stated = next((int(m.group(1)) for p in preamble if (m := re.match(r"(\d+) codes", p))), None)
    if stated is not None and stated != len(records):
        raise ValueError(f"sheet states {stated} codes but {len(records)} rows were read")
    return neutralize({
        "source": {
            "workbook": path.name,
            "sheet": SHEET,
            "sheet_title": preamble[0] if preamble else None,
            "sheet_note": preamble[1] if len(preamble) > 1 else None,
            "workbook_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "imported_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
            "record_count": len(records),
        },
        "columns": COLUMNS,
        "records": records,
    })


def neutralize(snapshot: dict) -> dict:
    """Replace sheet names that identify people with "Source sheet N" and drop the workbook location."""
    labels: dict[str, str] = {}
    for rec in snapshot["records"]:
        for sheet in rec["source_sheets"]:
            labels.setdefault(sheet, f"Source sheet {len(labels) + 1}")
    names = {m.group(1): labels[sheet] for sheet in labels if (m := PERSONAL_SHEET_RE.match(sheet))}
    for rec in snapshot["records"]:
        rec["source_sheets"] = [labels[sheet] for sheet in rec["source_sheets"]]
    source = snapshot["source"]
    source.pop("location", None)
    for name, label in names.items():
        if source.get("sheet_note"):
            source["sheet_note"] = re.sub(rf"\b{name}(?:'?s)?\b", label, source["sheet_note"])
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b", re.I) if names else None
    leaks = sorted({f"{rec['code']}.{key}" for rec in snapshot["records"] for key, value in rec.items()
                    if pattern and isinstance(value, str) and pattern.search(value)}
                   | {f"source.{key}" for key, value in source.items()
                      if pattern and isinstance(value, str) and pattern.search(value)})
    if leaks:
        raise ValueError(f"personal sheet names still appear in: {leaks}")
    return snapshot


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workbook", type=Path, required=True, help="path to NAICS Codes for Space Economy.xlsx")
    ap.add_argument("--check", action="store_true", help="fail if the snapshot differs from the workbook")
    args = ap.parse_args()
    snapshot = read_workbook(args.workbook)
    if args.check:
        current = json.loads(OUT.read_text())
        if (current["records"], current["source"].get("sheet_note")) != (snapshot["records"], snapshot["source"]["sheet_note"]):
            print(f"DRIFT: {OUT.name} records differ from {args.workbook.name}; re-run the import", file=sys.stderr)
            return 1
        print(f"OK: snapshot matches workbook ({snapshot['source']['record_count']} records)")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {snapshot['source']['record_count']} records to {OUT}")
    print(f"wrote {export_csv.write_csv(snapshot)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
