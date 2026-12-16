"""Read-only lookup over the bundled space-economy NAICS Combined Sheet snapshot."""
import json
import re
from collections import Counter, defaultdict
from importlib import resources
from typing import Any

LEVEL_ALIASES = {
    "6": "6-digit code", "6-digit": "6-digit code", "6-digit code": "6-digit code",
    "8": "8-digit extension", "8-digit": "8-digit extension", "8-digit extension": "8-digit extension",
    "range": "Code range", "code range": "Code range",
}
SEARCH_FIELDS = ("code", "title", "relevance", "rationale", "caveat", "example_companies",
                 "subcode_meaning", "review_notes", "segment", "basket")
SUMMARY_FIELDS = ("code", "title", "code_level", "parent_code", "score", "basket", "segment", "selected")


class NaicsReference:
    def __init__(self, snapshot: dict | None = None):
        if snapshot is None:
            snapshot = json.loads(resources.files(__package__).joinpath("data/combined_sheet.json").read_text())
        self.source = snapshot["source"]
        self.records: list[dict] = snapshot["records"]
        if len(self.records) != self.source["record_count"]:
            raise RuntimeError("bundled snapshot is corrupt: record_count mismatch")
        self.by_code = {r["code"]: r for r in self.records}
        self.children = defaultdict(list)
        for r in self.records:
            parent = r["parent_code"] or (r["range_start"][:6] if r["code_level"] == "Code range" else None)
            if parent:
                self.children[parent].append(r["code"])
        self.baskets = sorted({r["basket"] for r in self.records if r["basket"]})
        self.segments = sorted({r["segment"] for r in self.records if r["segment"]})

    @staticmethod
    def _choice(value: str | None, allowed: list[str], name: str) -> str | None:
        if value is None:
            return None
        match = next((a for a in allowed if a.lower() == value.strip().lower()), None)
        if match is None:
            raise ValueError(f"unknown {name} {value!r}; allowed: {allowed}")
        return match

    def _scoring_sheets(self) -> str:
        scored = [set(r["source_sheets"]) for r in self.records if r["score"] is not None]
        common = sorted(set.intersection(*scored)) if scored else []
        return " and ".join(common) or "the scoring source sheet"

    def info(self) -> dict[str, Any]:
        orphans = sorted(r["code"] for r in self.records if r["parent_code"] and r["parent_code"] not in self.by_code)
        return {
            "source": self.source,
            "record_count": len(self.records),
            "counts_by_code_level": dict(Counter(r["code_level"] for r in self.records)),
            "counts_by_basket": dict(Counter(r["basket"] or "(unscored)" for r in self.records)),
            "scored_records": sum(r["score"] is not None for r in self.records),
            "selected_records": sum(r["selected"] is True for r in self.records),
            "baskets": self.baskets,
            "segments": self.segments,
            "fields": list(self.records[0].keys()),
            "data_quality_notes": [
                f"Only rows carried from {self._scoring_sheets()} have score/basket/segment/selected; "
                "most 8-digit rows are unscored.",
                "8-digit extensions are not part of official 2022 NAICS (6-digit max); they appear to be business-list vendor extensions.",
                "original_sub_parent is retained verbatim and contains mixed counts and Excel-mangled dates.",
                f"Parent codes not present in the sheet: {orphans}" if orphans else "All parent codes resolve.",
                "The code range is retained as supplied and not expanded.",
            ],
            "limitations": (
                "Draft analyst reference (basket_version draft-v0.1), not an official Census space-economy definition. "
                "Scores and baskets are judgments; caveats describe known non-space activity inside each code."
            ),
        }

    def search(self, query: str | None = None, basket: str | None = None, segment: str | None = None,
               code_level: str | None = None, min_score: int | None = None, selected_only: bool = False,
               parent_code: str | None = None, sort: str = "code", limit: int = 25) -> dict[str, Any]:
        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200")
        if sort not in ("code", "score"):
            raise ValueError("sort must be 'code' or 'score'")
        basket = self._choice(basket, self.baskets, "basket")
        segment = self._choice(segment, self.segments, "segment")
        if code_level is not None:
            if code_level.strip().lower() not in LEVEL_ALIASES:
                raise ValueError(f"unknown code_level {code_level!r}; use 6-digit, 8-digit or range")
            code_level = LEVEL_ALIASES[code_level.strip().lower()]
        if parent_code is not None:
            parent_code = self.normalize_code(parent_code)
        terms = [t for t in (query or "").lower().split() if t]
        hits = []
        for r in self.records:
            if basket and r["basket"] != basket or segment and r["segment"] != segment:
                continue
            if code_level and r["code_level"] != code_level:
                continue
            if min_score is not None and (r["score"] is None or r["score"] < min_score):
                continue
            if selected_only and r["selected"] is not True:
                continue
            if parent_code and r["code"] not in self.children.get(parent_code, []):
                continue
            if terms:
                haystack = " ".join(str(r[f]) for f in SEARCH_FIELDS if r[f]).lower()
                if not all(t in haystack for t in terms):
                    continue
            hits.append(r)
        if sort == "score":
            hits.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["code"]))
        else:
            hits.sort(key=lambda r: r["code"])
        return {
            "total_matches": len(hits),
            "returned": min(len(hits), limit),
            "codes": [{k: r[k] for k in SUMMARY_FIELDS} for r in hits[:limit]],
        }

    @staticmethod
    def normalize_code(code: str | int) -> str:
        digits = re.sub(r"[\s.\-]", "", str(code))
        if not digits.isdigit() or len(digits) not in (2, 3, 4, 5, 6, 8):
            raise ValueError(f"{code!r} is not a NAICS code (2–6 digits, or an 8-digit extension)")
        return digits

    def get(self, code: str | int) -> dict[str, Any]:
        raw = str(code).strip()
        if raw in self.by_code:
            norm = raw
        else:
            norm = self.normalize_code(raw)
        record = self.by_code.get(norm)
        matched_via = "exact"
        if record is None:
            record = next((r for r in self.records if r["code_level"] == "Code range"
                           and len(norm) == 8 and r["range_start"] <= norm <= r["range_end"]), None)
            matched_via = "code range"
        if record is None:
            prefix = [r["code"] for r in self.records if r["code"].startswith(norm)][:50]
            hint = f" Codes starting with {norm}: {prefix}" if prefix else ""
            raise ValueError(f"code {norm} is not in the space-economy reference.{hint}")
        parent = self.by_code.get(record["parent_code"]) if record["parent_code"] else None
        return {
            "matched_via": matched_via,
            "record": record,
            "parent": {k: parent[k] for k in SUMMARY_FIELDS} if parent else None,
            "parent_in_reference": parent is not None if record["parent_code"] else None,
            "children": [{k: self.by_code[c][k] for k in SUMMARY_FIELDS} for c in self.children.get(record["code"], [])],
        }

    def basket_summary(self) -> dict[str, Any]:
        out: dict[str, dict] = {}
        for r in sorted(self.records, key=lambda r: (-(r["score"] or 0), r["code"])):
            if not r["basket"]:
                continue
            b = out.setdefault(r["basket"], {"basket": r["basket"], "code_count": 0, "segments": {}})
            b["code_count"] += 1
            b["segments"].setdefault(r["segment"], []).append(
                {"code": r["code"], "title": r["title"], "score": r["score"], "selected": r["selected"]})
        order = ["Core", "Government", "Direct mixed", "Enabling", "Extended"]
        baskets = sorted(out.values(), key=lambda b: order.index(b["basket"]) if b["basket"] in order else 99)
        return {
            "basket_version": next((r["basket_version"] for r in self.records if r["basket_version"]), None),
            "baskets": baskets,
            "unscored_records": sum(not r["basket"] for r in self.records),
        }
