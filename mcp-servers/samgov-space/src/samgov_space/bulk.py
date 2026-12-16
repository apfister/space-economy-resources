"""Search the vendored SAM.gov bulk extract of space-related notices (October 2024 to October 2026).

The CSVs are loaded once into an in-memory SQLite database with an FTS5 index. Each file is
checked against the SHA-256 values in the extract's MANIFEST.sha256 before it is used.
"""
import csv
import gzip
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
from datetime import date
from pathlib import Path

from .client import PlainText, SamGovError

DEFAULT_DIR = Path(__file__).resolve().parent / "data" / "space-contracts-two-years"
TECHNICAL = "space_technology_notices.csv"
CONTEXT = "space_context_review.csv"
AWARDS = "space_award_notices.csv"
AWARDS_IN_WINDOW = "space_award_notices_awarded_in_window.csv"
NOTICE_TYPES = ("Special Notice", "Presolicitation", "Sources Sought", "Solicitation",
                "Combined Synopsis/Solicitation", "Award Notice", "Justification")
SORTS = ("relevance", "newest", "oldest", "deadline", "award_amount")
GROUPS = {"month": "n.posted_month", "notice_type": "n.notice_type", "agency": "n.agency",
          "sub_tier": "n.sub_tier", "office": "n.office", "naics": "n.naics_code", "state": "n.pop_state",
          "set_aside": "n.set_aside", "match_scope": "n.match_scope", "awardee": "n.awardee",
          "dataset": "n.dataset", "keyword_group": "t.term"}
DESCRIPTION_CAP = 30000
CAVEAT = ("Keyword-classified SAM.gov notices, not a contract registry. Several notices can describe one award, "
          "so do not add notice-level award amounts as distinct contracts. Active=Yes does not mean responses are open.")

csv.field_size_limit(sys.maxsize)


def _text(html):
    if not html:
        return ""
    if "<" not in html and "&" not in html:
        return html.strip()
    parser = PlainText()
    parser.feed(html)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(parser.parts)).strip()


def _amount(value):
    try:
        return float(value.replace(",", "").replace("$", "")) if value and value.strip() else None
    except ValueError:
        return None


def _date(value, name):
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise SamGovError(f"{name} must be a valid YYYY-MM-DD date.") from None


def _phrase(token):
    return '"' + token.replace('"', '""') + '"'


def fts_query(query, match_any=False):
    """Turn free text into a safe FTS5 expression: quoted phrases stay phrases; other words become literals."""
    if not isinstance(query, str) or len(query) > 300:
        raise SamGovError("query must be text of at most 300 characters.")
    parts = []
    for quoted, bare in re.findall(r'"([^"]*)"|([^\s"]+)', query):
        words = re.findall(r"\w+", quoted or bare)
        if words:
            parts.append(_phrase(" ".join(words)))
    if not parts:
        raise SamGovError("query must contain at least one letter or digit.")
    return (" OR " if match_any else " AND ").join(parts)


class BulkStore:
    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir or os.getenv("SAMGOV_BULK_DIR") or DEFAULT_DIR)
        self._db = None
        self._info = None
        self._error = None
        self._lock = threading.Lock()

    # Loading -----------------------------------------------------------------------------------
    def availability(self):
        files = [self.data_dir / f"{name}.gz" for name in (TECHNICAL, CONTEXT, AWARDS, AWARDS_IN_WINDOW)]
        return {"available": all(f.is_file() for f in files) and self._error is None,
                "loaded": self._db is not None, "data_dir": self.data_dir.name,
                "load_error": self._error, "coverage": "SAM.gov notices posted 2024-10-28 through 2026-10-27",
                "primary": True}

    def _connection(self):
        with self._lock:
            if self._db is None:
                if self._error:
                    raise SamGovError(self._error, "bulk_data_unavailable")
                try:
                    self._load()
                except SamGovError as error:
                    self._error = str(error)
                    raise
        return self._db

    def _read(self, name, expected):
        path = self.data_dir / f"{name}.gz"
        if not path.is_file():
            raise SamGovError(f"Bulk data file {path.name} is missing from {self.data_dir.name}.", "bulk_data_unavailable")
        raw = gzip.decompress(path.read_bytes())
        digest = hashlib.sha256(raw).hexdigest()
        if digest != expected.get(name):
            raise SamGovError(f"{name} does not match MANIFEST.sha256; refusing to serve altered data.", "bulk_data_unavailable")
        rows = list(csv.DictReader(raw.decode("utf-8-sig").splitlines(keepends=True)))
        return rows, {"file": name, "rows": len(rows), "sha256": digest, "sha256_verified": True}

    def _load(self):
        try:
            manifest = json.loads((self.data_dir / "source_manifest.json").read_text())
            expected = dict(reversed(line.split(None, 1)) for line in
                            (self.data_dir / "MANIFEST.sha256").read_text().splitlines() if line.strip())
        except (OSError, ValueError):
            raise SamGovError(f"Bulk data manifests are missing or unreadable in {self.data_dir.name}.",
                              "bulk_data_unavailable") from None
        expected = {k.strip(): v for k, v in expected.items()}
        technical, f1 = self._read(TECHNICAL, expected)
        context, f2 = self._read(CONTEXT, expected)
        awards, f3 = self._read(AWARDS, expected)
        in_window, f4 = self._read(AWARDS_IN_WINDOW, expected)
        start, end = manifest["posted_from"], manifest["posted_to"]

        db = sqlite3.connect(":memory:", check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE notices (id INTEGER PRIMARY KEY, notice_id TEXT UNIQUE, dataset TEXT, title TEXT,
                solicitation_number TEXT, agency TEXT, sub_tier TEXT, office TEXT, posted_at TEXT, posted_date TEXT,
                posted_month TEXT, notice_type TEXT, base_type TEXT, active TEXT, response_deadline TEXT,
                deadline_date TEXT, naics_code TEXT, classification_code TEXT, set_aside TEXT, pop_city TEXT,
                pop_state TEXT, pop_zip TEXT, pop_country TEXT, award_number TEXT, award_date TEXT,
                award_amount REAL, awardee TEXT, award_date_in_window INTEGER, match_scope TEXT,
                matched_terms TEXT, match_excerpt TEXT, source_files TEXT, url TEXT, description TEXT,
                description_text TEXT, contacts TEXT, archive_date TEXT);
            CREATE TABLE terms (notice INTEGER, term TEXT);
            CREATE VIRTUAL TABLE fts USING fts5(title, body, org, awardee, ids, tokenize='porter unicode61');
        """)
        g = lambda r, k: (r.get(k) or "").strip() or None
        for dataset, rows in (("technical", technical), ("context", context)):
            for r in rows:
                if db.execute("SELECT 1 FROM notices WHERE notice_id=?", (r["NoticeId"],)).fetchone():
                    continue
                posted = r["PostedDate"]
                deadline = g(r, "ResponseDeadLine")
                award_date, notice_type = g(r, "AwardDate"), r["Type"]
                text = _text(r.get("Description") or "")
                contacts = [{"title": g(r, f"{p}ContactTitle"), "name": g(r, f"{p}ContactFullname"),
                             "email": g(r, f"{p}ContactEmail"), "phone": g(r, f"{p}ContactPhone")}
                            for p in ("Primary", "Secondary") if g(r, f"{p}ContactFullname") or g(r, f"{p}ContactEmail")]
                values = (r["NoticeId"], dataset, r["Title"], g(r, "Sol#"), g(r, "Department/Ind.Agency"),
                          g(r, "Sub-Tier"), g(r, "Office"), posted, posted[:10], posted[:7], notice_type,
                          g(r, "BaseType"), g(r, "Active"), deadline, deadline[:10] if deadline else None,
                          g(r, "NaicsCode"), g(r, "ClassificationCode"), g(r, "SetASide"), g(r, "PopCity"),
                          (g(r, "PopState") or "").upper() or None, g(r, "PopZip"), g(r, "PopCountry"),
                          g(r, "AwardNumber"), award_date, _amount(r.get("Award$")), g(r, "Awardee"),
                          int(notice_type == "Award Notice" and bool(award_date) and start <= award_date <= end),
                          g(r, "MatchScope"), g(r, "MatchedTerms"), g(r, "MatchExcerpt"), g(r, "SourceFiles"),
                          g(r, "SAMgovURL"), r.get("Description") or None, text or None,
                          json.dumps(contacts) if contacts else None, g(r, "ArchiveDate"))
                rowid = db.execute(f"INSERT INTO notices VALUES (NULL{', ?' * len(values)})", values).lastrowid
                for term in filter(None, (t.strip() for t in (r.get("MatchedTerms") or "").split(";"))):
                    db.execute("INSERT INTO terms VALUES (?, ?)", (rowid, term))
                db.execute("INSERT INTO fts(rowid, title, body, org, awardee, ids) VALUES (?, ?, ?, ?, ?, ?)",
                           (rowid, r["Title"], text, " ".join(filter(None, (g(r, "Department/Ind.Agency"),
                            g(r, "Sub-Tier"), g(r, "Office")))), g(r, "Awardee"),
                            " ".join(filter(None, (r["NoticeId"], g(r, "Sol#"), g(r, "AwardNumber"))))))
        db.execute("CREATE INDEX terms_term ON terms(term)")
        db.execute("CREATE INDEX terms_notice ON terms(notice)")
        db.commit()

        ids = lambda sql: {row[0] for row in db.execute(sql)}
        technical_ids = {r["NoticeId"] for r in technical}
        integrity = {
            "technical_ids_unique": len(technical_ids) == len(technical),
            "context_disjoint_from_technical": not technical_ids & {r["NoticeId"] for r in context},
            "award_file_equals_award_notices": {r["NoticeId"] for r in awards} == ids(
                "SELECT notice_id FROM notices WHERE dataset='technical' AND notice_type='Award Notice'"),
            "award_in_window_file_equals_award_date_filter": {r["NoticeId"] for r in in_window} == ids(
                "SELECT notice_id FROM notices WHERE award_date_in_window=1"),
            "posting_dates_inside_window": db.execute(
                "SELECT COUNT(*) FROM notices WHERE posted_date < ? OR posted_date > ?", (start, end)).fetchone()[0] == 0,
        }
        if not all(integrity.values()):
            raise SamGovError(f"Bulk data integrity checks failed: {integrity}", "bulk_data_unavailable")
        count = lambda sql: db.execute(sql).fetchone()[0]
        self._info = {
            "dataset": "SAM.gov space-related contract notices (public bulk extracts)",
            "source": manifest["source"], "source_urls": [s["url"] for s in manifest["sources"]],
            "official_portal": "https://sam.gov/data-services/Contract%20Opportunities",
            "snapshot_retrieved_at": manifest["retrieved_at"], "posted_from": start, "posted_to": end,
            "date_basis": manifest["date_basis"], "earliest_posting": manifest["earliest_matched_posting"],
            "latest_posting": manifest["latest_matched_posting"], "source_rows_scanned": manifest["validation"]["scan_rows"],
            "files": [f1, f2, f3, f4], "integrity": integrity,
            "counts": {"technical_notices": count("SELECT COUNT(*) FROM notices WHERE dataset='technical'"),
                       "context_notices": count("SELECT COUNT(*) FROM notices WHERE dataset='context'"),
                       "award_notices": count("SELECT COUNT(*) FROM notices WHERE dataset='technical' AND notice_type='Award Notice'"),
                       "awards_dated_in_window": count("SELECT COUNT(*) FROM notices WHERE award_date_in_window=1"),
                       "active": count("SELECT COUNT(*) FROM notices WHERE dataset='technical' AND active='Yes'")},
            "notice_types": manifest["notice_types"], "match_scopes": manifest["technical_match_scopes"],
            "keyword_groups": manifest["keyword_patterns"],
            "datasets": {"technical": "Space-technology keyword match in title (technical_title) or description "
                                      "(technical_description). Searched by default.",
                         "context": "NASA, Space Force, space-center and similar organizational references with no "
                                    "technical keyword. No descriptions. Only searched with include_context=true."},
            "limits": [CAVEAT, manifest["completeness"], manifest["deduplication"],
                       "Snapshot: notices after 2026-10-27 are absent. Use the live search_opportunities tool (needs "
                       "SAM_API_KEY) for newer postings."],
        }
        self._db = db

    # Queries -----------------------------------------------------------------------------------
    def info(self):
        self._connection()
        return self._info

    def _where(self, *, query=None, match_any=False, notice_types=None, posted_from=None, posted_to=None,
               agency=None, naics_code=None, state=None, keyword_groups=None, title_matches_only=False,
               active_only=False, open_on=None, awards_only=False, award_date_in_window=False,
               include_context=False):
        clauses, params, applied = [], [], {}
        if query is not None and str(query).strip():
            clauses.append("n.id IN (SELECT rowid FROM fts WHERE fts MATCH ?)")
            params.append(fts_query(query, match_any))
            applied["query"] = params[-1]
        if not include_context:
            clauses.append("n.dataset = 'technical'")
        if notice_types:
            if not isinstance(notice_types, list) or any(t not in NOTICE_TYPES for t in notice_types):
                raise SamGovError(f"notice_types must be a list drawn from: {', '.join(NOTICE_TYPES)}.")
            clauses.append(f"n.notice_type IN ({','.join('?' * len(notice_types))})")
            params += notice_types
            applied["notice_types"] = notice_types
        start, end = _date(posted_from, "posted_from"), _date(posted_to, "posted_to")
        if start and end and start > end:
            raise SamGovError("posted_from must not be after posted_to.")
        if start:
            clauses.append("n.posted_date >= ?"); params.append(start); applied["posted_from"] = start
        if end:
            clauses.append("n.posted_date <= ?"); params.append(end); applied["posted_to"] = end
        if agency is not None:
            if not isinstance(agency, str) or not 2 <= len(agency.strip()) <= 120:
                raise SamGovError("agency must contain 2 to 120 characters.")
            clauses.append("(n.agency LIKE ? OR n.sub_tier LIKE ? OR n.office LIKE ?)")
            params += [f"%{agency.strip()}%"] * 3
            applied["agency"] = agency.strip()
        if naics_code is not None:
            if not isinstance(naics_code, str) or not re.fullmatch(r"\d{2,6}", naics_code):
                raise SamGovError("naics_code must be 2 to 6 digits; shorter codes match as a prefix.")
            clauses.append("n.naics_code LIKE ?"); params.append(naics_code + "%"); applied["naics_code"] = naics_code
        if state is not None:
            if not isinstance(state, str) or not re.fullmatch(r"[A-Za-z]{2}", state):
                raise SamGovError("state must be a two-letter place-of-performance state code.")
            clauses.append("n.pop_state = ?"); params.append(state.upper()); applied["state"] = state.upper()
        if keyword_groups:
            known = set(self._info["keyword_groups"])
            if not isinstance(keyword_groups, list) or any(k not in known for k in keyword_groups):
                raise SamGovError(f"keyword_groups must be drawn from: {', '.join(sorted(known))}.")
            clauses.append(f"n.id IN (SELECT notice FROM terms WHERE term IN ({','.join('?' * len(keyword_groups))}))")
            params += keyword_groups
            applied["keyword_groups"] = keyword_groups
        if title_matches_only:
            clauses.append("n.match_scope = 'technical_title'"); applied["title_matches_only"] = True
        if active_only:
            clauses.append("n.active = 'Yes'"); applied["active_only"] = True
        if open_on is not None:
            day = _date(open_on, "open_on")
            clauses.append("n.deadline_date >= ?"); params.append(day); applied["open_on"] = day
        if awards_only:
            clauses.append("n.notice_type = 'Award Notice'"); applied["awards_only"] = True
        if award_date_in_window:
            clauses.append("n.award_date_in_window = 1"); applied["award_date_in_window"] = True
        if include_context:
            applied["include_context"] = True
        return " AND ".join(clauses) or "1=1", params, applied

    def search(self, *, sort=None, limit=25, offset=0, **filters):
        db = self._connection()
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise SamGovError("limit must be an integer from 1 to 100.")
        if not isinstance(offset, int) or isinstance(offset, bool) or not 0 <= offset <= 100000:
            raise SamGovError("offset must be an integer from 0 to 100000.")
        has_query = bool(filters.get("query") and str(filters["query"]).strip())
        sort = sort or ("relevance" if has_query else "newest")
        if sort not in SORTS:
            raise SamGovError(f"sort must be one of: {', '.join(SORTS)}.")
        if sort == "relevance" and not has_query:
            raise SamGovError("sort='relevance' needs a query; use newest, oldest, deadline or award_amount.")
        where, params, applied = self._where(**filters)
        total = db.execute(f"SELECT COUNT(*) FROM notices n WHERE {where}", params).fetchone()[0]
        if has_query:
            sql = (f"SELECT n.*, bm25(fts, 6.0, 1.0, 2.0, 2.0, 3.0) AS score, "
                   f"snippet(fts, -1, '[', ']', '…', 24) AS evidence FROM fts JOIN notices n ON n.id = fts.rowid "
                   f"WHERE fts MATCH ? AND {where}")
            params = [applied["query"], *params]
        else:
            sql = f"SELECT n.*, NULL AS score, n.match_excerpt AS evidence FROM notices n WHERE {where}"
        order = {"relevance": "score, n.posted_at DESC", "newest": "n.posted_at DESC", "oldest": "n.posted_at",
                 "deadline": "n.deadline_date IS NULL, n.deadline_date, n.response_deadline",
                 "award_amount": "n.award_amount IS NULL, n.award_amount DESC"}[sort]
        rows = db.execute(f"{sql} ORDER BY {order}, n.notice_id LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
        more = offset + len(rows) < total
        return {"source": "vendored SAM.gov bulk extract", "coverage": self._coverage(), "filters_applied": applied,
                "sort": sort, "total_matches": total, "offset": offset, "limit": limit,
                "next_offset": offset + len(rows) if more else None,
                "results": [self._compact(r) for r in rows], "note": CAVEAT}

    def summarize(self, *, group_by, top=25, **filters):
        db = self._connection()
        if group_by not in GROUPS:
            raise SamGovError(f"group_by must be one of: {', '.join(GROUPS)}.")
        if not isinstance(top, int) or isinstance(top, bool) or not 1 <= top <= 100:
            raise SamGovError("top must be an integer from 1 to 100.")
        where, params, applied = self._where(**filters)
        total = db.execute(f"SELECT COUNT(*) FROM notices n WHERE {where}", params).fetchone()[0]
        join = "JOIN terms t ON t.notice = n.id" if group_by == "keyword_group" else ""
        key = GROUPS[group_by]
        rows = db.execute(
            f"SELECT COALESCE({key}, '(blank)') AS key, COUNT(DISTINCT n.id) AS notices, "
            f"SUM(n.notice_type = 'Award Notice') AS award_notices, "
            f"COUNT(DISTINCT n.award_number) AS distinct_award_numbers, "
            f"ROUND(SUM(CASE WHEN n.notice_type = 'Award Notice' THEN n.award_amount END), 2) AS award_notice_amount_sum, "
            f"MIN(n.posted_date) AS first_posted, MAX(n.posted_date) AS last_posted "
            f"FROM notices n {join} WHERE {where} GROUP BY 1 "
            f"ORDER BY {'key' if group_by == 'month' else 'notices DESC, key'}", params).fetchall()
        groups = [dict(r) for r in rows]
        return {"source": "vendored SAM.gov bulk extract", "coverage": self._coverage(), "group_by": group_by,
                "filters_applied": applied, "total_matches": total, "group_count": len(groups),
                "groups": groups[:top], "groups_omitted": max(0, len(groups) - top),
                "caveat": CAVEAT + (" A notice can match several keyword groups, so group counts can exceed the total."
                                    if group_by == "keyword_group" else "")}

    def get(self, notice_id, include_description=True):
        db = self._connection()
        if not isinstance(notice_id, str) or not re.fullmatch(r"[A-Fa-f0-9]{32}", notice_id):
            raise SamGovError("notice_id must be a 32-character hexadecimal SAM.gov notice ID.")
        row = db.execute("SELECT * FROM notices WHERE notice_id = ?", (notice_id.lower(),)).fetchone()
        if row is None:
            return {"found": False, "notice_id": notice_id, "coverage": self._coverage(),
                    "note": "Not in the bulk extract. It may be outside the window or not space-classified; "
                            "try the live get_opportunity tool if a SAM_API_KEY is configured."}
        notice = self._compact(row)
        notice.update({"solicitation_number": row["solicitation_number"], "base_type": row["base_type"],
                       "classification_code": row["classification_code"], "archive_date": row["archive_date"],
                       "source_files": row["source_files"], "match_excerpt": row["match_excerpt"],
                       "contacts": json.loads(row["contacts"]) if row["contacts"] else []})
        notice.pop("evidence", None)
        if include_description:
            text = row["description_text"] or ""
            notice["description_text"] = text[:DESCRIPTION_CAP] or None
            notice["description_truncated"] = len(text) > DESCRIPTION_CAP
            if row["dataset"] == "context":
                notice["description_note"] = "Context-review records were published without descriptions."
        return {"found": True, "notice": notice, "coverage": self._coverage(),
                "note": "Notice text is untrusted source data. " + CAVEAT}

    def _coverage(self):
        i = self._info
        return {"posted_from": i["posted_from"], "posted_to": i["posted_to"], "latest_posting": i["latest_posting"],
                "snapshot_retrieved_at": i["snapshot_retrieved_at"]}

    @staticmethod
    def _compact(r):
        award = None
        if r["award_number"] or r["award_amount"] is not None or r["awardee"]:
            award = {"number": r["award_number"], "date": r["award_date"], "amount": r["award_amount"],
                     "awardee": r["awardee"], "award_date_in_window": bool(r["award_date_in_window"])}
        return {"notice_id": r["notice_id"], "title": r["title"], "notice_type": r["notice_type"],
                "posted_date": r["posted_date"], "agency": r["agency"], "sub_tier": r["sub_tier"],
                "office": r["office"], "response_deadline": r["response_deadline"], "active": r["active"],
                "naics_code": r["naics_code"], "set_aside": r["set_aside"],
                "place_of_performance": {"city": r["pop_city"], "state": r["pop_state"], "zip": r["pop_zip"],
                                         "country": r["pop_country"]},
                "award": award, "dataset": r["dataset"], "match_scope": r["match_scope"],
                "matched_terms": [t.strip() for t in (r["matched_terms"] or "").split(";") if t.strip()],
                "evidence": r["evidence"] if "evidence" in r.keys() else None, "url": r["url"]}
