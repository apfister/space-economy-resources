"""End-to-end check of the SAM.gov bulk-data tools over real MCP stdio.

Launches the server with the command in this folder's mcp.json (the one plugin hosts run, with
${PLUGIN_ROOT} set to this folder), without SAM_API_KEY, and checks every answer against the
extract's source_manifest.json and the bundled CSVs. Writes a transcript, assertion list and data
hashes to artifacts/e2e-bulk/<UTC timestamp>/ (or --out DIR).

    uv run --frozen python tools/e2e_bulk.py [--out DIR]
"""
import csv
import gzip
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().parents[1]
DATA = SERVER / "src" / "samgov_space" / "data" / "space-contracts-two-years"
MANIFEST = json.loads((DATA / "source_manifest.json").read_text())
KNOWN_AWARD = "b4ab1ce95b624d8481e45f4570f2090c"

csv.field_size_limit(sys.maxsize)


def read_csv(name):
    with gzip.open(DATA / f"{name}.gz", "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class Run:
    def __init__(self, session):
        self.session, self.calls, self.checks = session, [], []

    async def call(self, tool, args=None, expect_error=False):
        started = time.perf_counter()
        result = await self.session.call_tool(tool, args or {})
        elapsed = round((time.perf_counter() - started) * 1000)
        data = result.structuredContent
        text = " ".join(getattr(c, "text", "") for c in result.content)
        self.calls.append({"tool": tool, "arguments": args or {}, "is_error": result.isError, "ms": elapsed,
                           "response": data if data is not None else text[:2000]})
        self.check(f"{tool} {'fails' if expect_error else 'succeeds'} for {json.dumps(args or {})[:120]}",
                   result.isError == expect_error, text[:300] if result.isError != expect_error else None)
        return text if expect_error else data

    def check(self, name, ok, detail=None):
        self.checks.append({"check": name, "passed": bool(ok), **({"detail": detail} if detail else {})})
        print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail and not ok else ""))


async def scenario(params):
    with anyio.fail_after(240):
        return await _scenario(params)


async def _scenario(params):
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            r = Run(session)
            tools = {t.name: t for t in (await session.list_tools()).tools}
            bulk_tools = {"bulk_dataset_info", "search_bulk_notices", "summarize_bulk_notices", "get_bulk_notice"}
            r.check("all 9 tools are discoverable", set(tools) == bulk_tools | {
                "samgov_status", "search_space_opportunities", "search_opportunities", "get_opportunity",
                "get_notice_description"}, sorted(tools))
            r.check("every tool is read-only", all(t.annotations.readOnlyHint for t in tools.values()))

            status = await r.call("samgov_status")
            r.check("status works without a SAM.gov key", status["api_key_configured"] is False)
            r.check("status reports bulk data as primary", status["bulk_data"]["available"] is True)

            started = time.perf_counter()
            info = await r.call("bulk_dataset_info")
            load_ms = round((time.perf_counter() - started) * 1000)
            r.check(f"first load and index build under 20 s ({load_ms} ms)", load_ms < 20000)
            counts, expected = info["counts"], MANIFEST["output_counts"]
            r.check("technical notice count matches manifest", counts["technical_notices"] == expected["space_technology_notices.csv"])
            r.check("context notice count matches manifest", counts["context_notices"] == expected["space_context_review.csv"])
            r.check("award notice count matches manifest", counts["award_notices"] == expected["space_award_notices.csv"])
            r.check("awarded-in-window count matches manifest",
                    counts["awards_dated_in_window"] == expected["space_award_notices_awarded_in_window.csv"])
            r.check("every bundled CSV matches MANIFEST.sha256", all(f["sha256_verified"] for f in info["files"])
                    and len(info["files"]) == 4)
            r.check("integrity cross-checks pass", all(info["integrity"].values()), info["integrity"])
            r.check("coverage window reported", (info["posted_from"], info["posted_to"]) == ("2024-10-28", "2026-10-28"))

            types = await r.call("summarize_bulk_notices", {"group_by": "notice_type", "top": 50})
            r.check("notice-type totals match manifest",
                    {g["key"]: g["notices"] for g in types["groups"]} == MANIFEST["notice_types"])
            months = await r.call("summarize_bulk_notices", {"group_by": "month", "top": 100})
            r.check("monthly totals match manifest (25 months)",
                    {g["key"]: g["notices"] for g in months["groups"]} == MANIFEST["monthly_technical_notice_counts"])
            scopes = await r.call("summarize_bulk_notices", {"group_by": "match_scope"})
            r.check("match-scope totals match manifest",
                    {g["key"]: g["notices"] for g in scopes["groups"]} == MANIFEST["technical_match_scopes"])
            awards = await r.call("summarize_bulk_notices", {"group_by": "agency", "awards_only": True})
            r.check("award summary reports distinct award numbers and a caveat",
                    awards["total_matches"] == 156 and "distinct_award_numbers" in awards["groups"][0] and awards["caveat"])

            everything = await r.call("search_bulk_notices", {"include_context": True, "limit": 1})
            r.check("technical + context search spans 9,729 notices", everything["total_matches"] == 4945 + 4784)
            in_window = await r.call("search_bulk_notices", {"award_date_in_window": True, "limit": 100})
            ids = {row["NoticeId"] for row in read_csv("space_award_notices_awarded_in_window.csv")}
            page2 = await r.call("search_bulk_notices", {"award_date_in_window": True, "limit": 100,
                                                         "offset": in_window["next_offset"]})
            got = {x["notice_id"] for x in in_window["results"] + page2["results"]}
            r.check("paging returns exactly the awarded-in-window notice IDs", got == ids and page2["next_offset"] is None)

            launch = await r.call("search_bulk_notices", {"query": "\"launch vehicle\"", "limit": 10})
            r.check("phrase query finds launch-vehicle notices", launch["total_matches"] > 50 and launch["results"])
            detail = await r.call("get_bulk_notice", {"notice_id": launch["results"][0]["notice_id"]})
            body = (detail["notice"]["title"] + " " + (detail["notice"].get("description_text") or "")).lower()
            r.check("top phrase result really contains the phrase", "launch vehicle" in body)

            ranked = await r.call("search_bulk_notices", {"query": "ground station", "sort": "relevance", "limit": 5})
            r.check("relevance search returns highlighted evidence",
                    ranked["results"] and all("[" in (x["evidence"] or "") for x in ranked["results"]))
            hostile = await r.call("search_bulk_notices", {"query": "satellite AND (NEAR \"* : -", "limit": 3})
            r.check("FTS operator characters are treated as text", hostile["total_matches"] > 0)
            await r.call("search_bulk_notices", {"query": "()*:\"\"", "limit": 3}, expect_error=True)

            naics = await r.call("search_bulk_notices", {"naics_code": "3364", "limit": 100})
            r.check("NAICS prefix filter", naics["results"] and all(x["naics_code"].startswith("3364") for x in naics["results"]))
            florida = await r.call("search_bulk_notices", {"state": "fl", "notice_types": ["Solicitation"], "limit": 100})
            r.check("state + notice type filters", florida["results"] and all(
                x["place_of_performance"]["state"] == "FL" and x["notice_type"] == "Solicitation" for x in florida["results"]))
            open_ = await r.call("search_bulk_notices", {"open_on": "2026-10-28", "sort": "deadline", "limit": 100})
            dl = [x["response_deadline"][:10] for x in open_["results"]]
            r.check("open_on keeps only deadlines on/after the date, sorted", dl and min(dl) >= "2026-10-28" and dl == sorted(dl))
            nasa = await r.call("search_bulk_notices", {"agency": "aeronautics", "keyword_groups": ["cislunar"], "limit": 100})
            r.check("agency + keyword group filters", nasa["results"] and all(
                "cislunar" in x["matched_terms"] and "AERONAUTICS" in x["agency"] for x in nasa["results"]))
            window = await r.call("search_bulk_notices", {"posted_from": "2026-01-01", "posted_to": "2026-01-31", "limit": 1})
            r.check("posting-date window matches January 2026 count", window["total_matches"] == MANIFEST[
                "monthly_technical_notice_counts"]["2026-01"])
            money = await r.call("search_bulk_notices", {"awards_only": True, "sort": "award_amount", "limit": 5})
            amounts = [x["award"]["amount"] for x in money["results"]]
            r.check("award sort is descending by amount", amounts == sorted(amounts, reverse=True) and amounts[0] > 0)

            known = await r.call("get_bulk_notice", {"notice_id": KNOWN_AWARD})
            n = known["notice"]
            r.check("known award round-trips exactly", known["found"] and n["title"] == "GPS Satellite Simulator Award Notice"
                    and n["award"]["amount"] == 484243.0 and n["url"].endswith(f"{KNOWN_AWARD}/view"))
            missing = await r.call("get_bulk_notice", {"notice_id": "0" * 32})
            r.check("unknown notice is reported, not invented", missing["found"] is False)
            await r.call("get_bulk_notice", {"notice_id": "not-an-id"}, expect_error=True)
            await r.call("search_bulk_notices", {"limit": 0}, expect_error=True)
            await r.call("search_bulk_notices", {"posted_from": "2026-02-30"}, expect_error=True)
            await r.call("search_bulk_notices", {"posted_from": "2026-05-01", "posted_to": "2026-01-01"}, expect_error=True)
            await r.call("search_bulk_notices", {"sort": "relevance"}, expect_error=True)
            await r.call("summarize_bulk_notices", {"group_by": "color"}, expect_error=True)
            api = await r.call("search_space_opportunities", {"terms": ["satellite"]}, expect_error=True)
            r.check("live API tools still fail safely without a key", "SAM_API_KEY" in api)
            return r


def main():
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else None
    config = json.loads((SERVER / "mcp.json").read_text())["mcpServers"]["samgov-space"]
    args = [a.replace("${PLUGIN_ROOT}", str(SERVER)) for a in config["args"]]
    env = {k: v for k, v in os.environ.items() if k not in {"SAM_API_KEY", "SAMGOV_BULK_DIR", "VIRTUAL_ENV"}}
    params = StdioServerParameters(command=config["command"], args=args, cwd=str(SERVER), env=env)
    run = anyio.run(scenario, params)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = out or SERVER / "artifacts" / "e2e-bulk" / stamp
    out.mkdir(parents=True, exist_ok=True)
    git = lambda *a: subprocess.run(["git", *a], cwd=SERVER, capture_output=True, text=True).stdout.strip()
    data_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(DATA.iterdir())}
    passed = sum(c["passed"] for c in run.checks)
    summary = {"suite": "samgov-bulk-e2e", "ran_at": stamp, "git_commit": git("rev-parse", "HEAD"),
               "server_dir_dirty": bool(git("status", "--porcelain", "--", ".")),
               "launch": {"command": config["command"], "args": config["args"], "PLUGIN_ROOT": "this folder",
                          "SAM_API_KEY": "removed"},
               "checks_passed": passed, "checks_total": len(run.checks), "bundled_file_sha256": data_hashes,
               "reproduce": "cd mcp-servers/samgov-space && uv run --frozen python tools/e2e_bulk.py"}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "checks.json").write_text(json.dumps(run.checks, indent=2) + "\n")
    (out / "transcript.json").write_text(json.dumps(run.calls, indent=2, ensure_ascii=False) + "\n")
    print(f"\n{passed}/{len(run.checks)} checks passed. Artifacts: {out}")
    sys.exit(0 if passed == len(run.checks) else 1)


if __name__ == "__main__":
    main()
