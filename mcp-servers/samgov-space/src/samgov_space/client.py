"""Bounded, read-only client for the official SAM.gov Opportunities API."""
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
import os
import re
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

API_URL = "https://api.sam.gov/opportunities/v2/search"
DESCRIPTION_URL = "https://api.sam.gov/prod/opportunities/v1/noticedesc"
SPACE_TERMS = ("satellite", "spacecraft", "launch vehicle", "space domain", "space situational",
               "space launch", "orbital", "space force")
SCOPE_NOTE = ("Title searches are discovery aids, not a complete space procurement inventory. "
              "Active does not mean the response deadline is still open. Dates and notice types are source values.")


class SamGovError(Exception):
    def __init__(self, message, code="invalid_input"):
        super().__init__(message)
        self.code = code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if not self.hidden and tag in {"p", "br", "li", "div", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _usable_key(value):
    # Some MCP hosts pass an unset variable through as the literal placeholder, e.g. "${SAM_API_KEY}".
    value = (value or "").strip()
    return "" if re.fullmatch(r"\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*", value) else value


def _check_notice_id(notice_id):
    if not isinstance(notice_id, str) or not re.fullmatch(r"[a-fA-F0-9]{32}|[a-fA-F0-9-]{36}", notice_id):
        raise SamGovError("notice_id must be a SAM.gov notice identifier (32 hex characters or UUID).")


def _plain_text(html):
    parser = PlainText()
    parser.feed(html)
    return "".join(parser.parts).strip()


class SamGovClient:
    def __init__(self, api_key=None, *, http=None, today=date.today):
        self.api_key = _usable_key(api_key if api_key is not None else os.getenv("SAM_API_KEY", ""))
        # A short connect timeout lets a black-holed IPv6 route fall back to IPv4 quickly.
        self.http = http or httpx.Client(timeout=httpx.Timeout(25.0, connect=5.0), follow_redirects=False)
        self.today = today

    def close(self):
        self.http.close()

    def status(self):
        return {"api_key_configured": bool(self.api_key), "endpoint": API_URL,
                "live_connectivity_tested": False, "default_space_terms": list(SPACE_TERMS),
                "note": "Configuration check only. Use a small search to test the key and connectivity."}

    def _scrub(self, value):
        if isinstance(value, dict):
            return {k: self._scrub(v) for k, v in value.items() if k.lower() not in {"api_key", "apikey"}}
        if isinstance(value, list):
            return [self._scrub(v) for v in value]
        if isinstance(value, str):
            value = re.sub(r"(?i)(api_key|apikey)=[^&\s\"<>]+", r"\1=[REDACTED]", value)
            return value.replace(self.api_key, "[REDACTED]") if self.api_key else value
        return value

    def _request(self, url, params):
        if not self.api_key:
            raise SamGovError("Set SAM_API_KEY locally before searching SAM.gov.", "missing_api_key")
        try:
            response = self.http.get(url, params={**params, "api_key": self.api_key}, follow_redirects=False)
        except httpx.TimeoutException:
            raise SamGovError("SAM.gov timed out. Try a narrower query later.", "timeout") from None
        except httpx.HTTPError:
            raise SamGovError("Could not reach SAM.gov. Check network and TLS configuration.", "network") from None
        status = response.status_code
        if status in (401, 403):
            raise SamGovError("SAM.gov rejected authentication. Check the configured API key and access.", "authentication")
        if status == 429:
            raise SamGovError("SAM.gov rate limit reached. Wait before retrying; no automatic retries were made.", "rate_limited")
        if status == 404:
            raise SamGovError("SAM.gov returned no data for this request (HTTP 404).", "no_data")
        if status != 200:
            raise SamGovError(f"SAM.gov returned HTTP {status}; no upstream body or request URL is exposed.", "upstream")
        try:
            data = response.json()
        except ValueError:
            raise SamGovError("SAM.gov returned invalid JSON.", "invalid_response") from None
        if not isinstance(data, dict) or any(k in data for k in ("error", "errorCode", "errorMessage")):
            raise SamGovError("SAM.gov returned an error or unrecognized payload.", "invalid_response")
        return data

    def _window(self, posted_from, posted_to, default_days=30):
        try:
            end = date.fromisoformat(posted_to) if posted_to else self.today()
            start = date.fromisoformat(posted_from) if posted_from else end - timedelta(days=default_days)
        except (TypeError, ValueError):
            raise SamGovError("Dates must be valid YYYY-MM-DD calendar dates.") from None
        if start > end or (end - start).days > 365:
            raise SamGovError("posted_from must precede posted_to, with a window no longer than 365 days.")
        return start, end

    def search(self, *, title=None, posted_from=None, posted_to=None, naics_code=None,
               procurement_type=None, solicitation_number=None, state=None, notice_id=None,
               page_size=25, offset=0):
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            raise SamGovError("page_size must be an integer from 1 to 100.")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise SamGovError("offset must be a nonnegative integer.")
        start, end = self._window(posted_from, posted_to)
        params = {"postedFrom": start.strftime("%m/%d/%Y"), "postedTo": end.strftime("%m/%d/%Y"),
                  "limit": page_size, "offset": offset}
        if title is not None:
            if not isinstance(title, str) or not title.strip() or len(title) > 200:
                raise SamGovError("title must contain 1 to 200 characters.")
            params["title"] = title.strip()
        if naics_code is not None:
            if not re.fullmatch(r"\d{6}", naics_code):
                raise SamGovError("naics_code must have six digits.")
            params["ncode"] = naics_code
        if procurement_type is not None:
            if procurement_type not in {"u", "p", "a", "r", "s", "o", "g", "k", "i"}:
                raise SamGovError("Use a documented procurement_type code: u, p, a, r, s, o, g, k, i.")
            params["ptype"] = procurement_type
        if solicitation_number is not None:
            if (not isinstance(solicitation_number, str) or not solicitation_number.strip()
                    or len(solicitation_number) > 100):
                raise SamGovError("solicitation_number must contain 1 to 100 characters.")
            params["solnum"] = solicitation_number.strip()
        if state is not None:
            if not isinstance(state, str) or not re.fullmatch(r"[A-Za-z]{2}", state.strip()):
                raise SamGovError("state must be a two-letter place-of-performance state code.")
            params["state"] = state.strip().upper()
        if notice_id is not None:
            _check_notice_id(notice_id)
            params["noticeid"] = notice_id
        payload = self._request(API_URL, params)
        rows, total = payload.get("opportunitiesData"), payload.get("totalRecords")
        if (not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows)
                or not isinstance(total, int) or isinstance(total, bool) or total < 0):
            raise SamGovError("SAM.gov search response is missing valid records or totalRecords.", "invalid_response")
        normalized = [self._normalize(r) for r in rows]
        # The API's offset is a page index (records offset * limit onward), not a record offset.
        more = offset * page_size + len(rows) < total
        return self._scrub({"source": API_URL, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                           "posted_from": start.isoformat(), "posted_to": end.isoformat(),
                           "total_records": total, "offset": offset, "page_size": page_size,
                           "next_offset": offset + 1 if more and rows else None,
                           "complete": not more and offset == 0, "opportunities": normalized, "note": SCOPE_NOTE,
                           "paging_warning": "API returned an empty page before totalRecords was reached." if more and not rows else None})

    def _normalize(self, row):
        notice_id = row.get("noticeId")
        return {"notice_id": notice_id, "title": row.get("title"),
                "solicitation_number": row.get("solicitationNumber"),
                "organization": row.get("fullParentPathName") or row.get("department"),
                "posted_date": row.get("postedDate"), "notice_type": row.get("type"),
                "active": row.get("active"), "response_deadline": row.get("responseDeadLine"),
                "naics_code": row.get("naicsCode"), "classification_code": row.get("classificationCode"),
                "set_aside": row.get("typeOfSetAsideDescription"),
                "url": f"https://sam.gov/opp/{notice_id}/view" if notice_id else None,
                "description_url": row.get("description"),
                "place_of_performance": row.get("placeOfPerformance"),
                "contacts": row.get("pointOfContact"), "award": row.get("award"),
                "attachment_links": row.get("resourceLinks") or []}

    def search_space(self, *, terms=None, posted_from=None, posted_to=None, active_only=True,
                     naics_code=None, procurement_type=None, state=None, page_size=25, offset=0,
                     max_results=50):
        terms = list(SPACE_TERMS) if terms is None else terms
        if (not isinstance(terms, list) or not 1 <= len(terms) <= 12
                or any(not isinstance(t, str) or not t.strip() or len(t) > 100 for t in terms)):
            raise SamGovError("Provide 1 to 12 nonempty title search terms (at most 100 characters each).")
        if not isinstance(max_results, int) or isinstance(max_results, bool) or not 1 <= max_results <= 200:
            raise SamGovError("max_results must be an integer from 1 to 200.")
        terms = list(dict.fromkeys(t.strip() for t in terms))
        # Validate common filters before making any calls, including when no key is set.
        self._window(posted_from, posted_to)
        found, queries, errors = {}, [], []
        for term in terms:
            try:
                page = self.search(title=term, posted_from=posted_from, posted_to=posted_to,
                                   naics_code=naics_code, procurement_type=procurement_type,
                                   state=state, page_size=page_size, offset=offset)
            except SamGovError as error:
                if error.code in {"invalid_input", "missing_api_key", "authentication"}:
                    raise
                errors.append({"term": term, **error.as_dict()})
                if error.code == "rate_limited":
                    break
                continue
            queries.append({"term": term, **{k: page[k] for k in
                            ("total_records", "offset", "next_offset", "complete", "paging_warning")}})
            for row in page["opportunities"]:
                if active_only and str(row["active"]).lower() != "yes":
                    continue
                identifier = row["notice_id"]
                if not identifier:
                    raise SamGovError("SAM.gov returned an opportunity without noticeId.", "invalid_response")
                if identifier not in found:
                    found[identifier] = {**row, "matched_terms": []}
                found[identifier]["matched_terms"].append(term)
        rows = sorted(found.values(), key=lambda r: (r["posted_date"] or "", r["notice_id"]), reverse=True)
        # Put stronger matches first, then newest among equally matched records.
        rows.sort(key=lambda r: len(r["matched_terms"]), reverse=True)
        return self._scrub({"source": API_URL, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                           "search_scope": "title", "terms": terms, "active_only": active_only,
                           "posted_from": self._window(posted_from, posted_to)[0].isoformat(),
                           "posted_to": self._window(posted_from, posted_to)[1].isoformat(),
                           "queries": queries, "errors": errors,
                           "unattempted_terms": [t for t in terms if t not in {q["term"] for q in queries} | {e["term"] for e in errors}],
                           "opportunities": rows[:max_results],
                           "unique_matches_in_fetched_pages": len(rows), "results_omitted": max(0, len(rows)-max_results),
                           "complete": not errors and len(queries) == len(terms) and len(rows) <= max_results and all(q["complete"] for q in queries),
                           "note": SCOPE_NOTE + " One API page per term; continue a term with search_opportunities and that query's next_offset (a page index). Completeness applies only to these title queries."})

    def get_opportunity(self, notice_id, *, posted_from=None, posted_to=None, include_description=True):
        start, end = self._window(posted_from, posted_to, default_days=365)
        page = self.search(notice_id=notice_id, posted_from=start.isoformat(), posted_to=end.isoformat(), page_size=1)
        matches = [r for r in page["opportunities"] if str(r["notice_id"]).lower() == notice_id.lower()]
        if not matches:
            return {"found": False, "posted_from": start.isoformat(), "posted_to": end.isoformat(),
                    "note": "Notice not returned in this date window. Try its original posting window; this does not prove it never existed."}
        row = matches[0]
        out = {"found": True, "opportunity": row, "source": page["source"],
               "retrieved_at": page["retrieved_at"], "posted_from": start.isoformat(), "posted_to": end.isoformat()}
        if include_description and row["description_url"] not in (None, "", "null"):
            try:
                url = urlsplit(row["description_url"])
                if (url.scheme != "https" or url.netloc != "api.sam.gov"
                        or url.path not in {"/prod/opportunities/v1/noticedesc", "/opportunities/v1/noticedesc"}
                        or parse_qs(url.query).get("noticeid") != [notice_id]):
                    raise SamGovError("Description link did not match the approved SAM.gov endpoint and notice.", "unsafe_description_url")
                payload = self._request(urlunsplit(("https", "api.sam.gov", url.path, "", "")), {"noticeid": notice_id})
                html = payload.get("description")
                if not isinstance(html, str):
                    raise SamGovError("SAM.gov description response did not contain description text.", "invalid_response")
                text = _plain_text(html)
                out["description_text"] = text[:30000]
                out["description_truncated"] = len(text) > 30000
            except SamGovError as error:
                out["description_error"] = error.as_dict()
        return self._scrub(out)

    def get_notice_description(self, notice_id, *, offset=0, max_chars=16000):
        _check_notice_id(notice_id)
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise SamGovError("offset must be a nonnegative integer.")
        if not isinstance(max_chars, int) or isinstance(max_chars, bool) or not 1 <= max_chars <= 50000:
            raise SamGovError("max_chars must be an integer from 1 to 50000.")
        try:
            payload = self._request(DESCRIPTION_URL, {"noticeid": notice_id})
        except SamGovError as error:
            if error.code != "no_data":
                raise
            payload = {}
        html = payload.get("description")
        if html is not None and not isinstance(html, str):
            raise SamGovError("SAM.gov description response did not contain description text.", "invalid_response")
        text = _plain_text(html) if html else ""
        end = offset + max_chars
        return self._scrub({"source": DESCRIPTION_URL, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                           "notice_id": notice_id, "url": f"https://sam.gov/opp/{notice_id}/view",
                           "description_available": bool(text), "description_chars": len(text),
                           "offset": offset, "description_text": text[offset:end] if text else None,
                           "next_offset": end if end < len(text) else None})
