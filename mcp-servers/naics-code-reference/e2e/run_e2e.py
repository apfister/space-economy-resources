"""End-to-end check: real MCP client -> real server process (stdio and streamable HTTP) -> bundled snapshot.

Run from mcp-servers/naics-code-reference:
    uv run --frozen python e2e/run_e2e.py [--out FILE]
Launches the server with the command in mcp.json (as plugin hosts do), checks the CSV export against the JSON
snapshot, and, when NAICS_WORKBOOK points to the source workbook, checks the snapshot for drift.
Writes artifacts/e2e-report.json (or --out FILE) and exits non-zero if any check fails.
"""
import asyncio
import csv
import datetime as dt
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "src/naics_code_reference/data/combined_sheet.json"
CSV_PATH = ROOT / "data/space-economy-naics-codes.csv"
ARTIFACT = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else ROOT / "artifacts/e2e-report.json"
TOOLS = {"naics_reference_info", "search_naics_codes", "get_naics_code", "naics_basket_summary"}

results: list[dict] = []


def check(name: str, ok: bool, detail=None):
    results.append({"check": name, "passed": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}")


async def call(session: ClientSession, tool: str, args: dict | None = None):
    res = await session.call_tool(tool, args or {})
    text = res.content[0].text if res.content else ""
    return res.isError, res.structuredContent, text


async def exercise(session: ClientSession, transport: str):
    p = f"[{transport}] "
    tools = (await session.list_tools()).tools
    check(p + "exposes exactly the four tools", {t.name for t in tools} == TOOLS, sorted(t.name for t in tools))
    check(p + "all tools are read-only", all(t.annotations.readOnlyHint and not t.annotations.destructiveHint for t in tools))
    if transport == "http":
        err, info, _ = await call(session, "naics_reference_info")
        check(p + "info over HTTP returns 133 records", not err and info["record_count"] == 133)
        return

    err, info, _ = await call(session, "naics_reference_info")
    check(p + "info: 133 records", not err and info["record_count"] == 133, info["source"])
    check(p + "info: no workbook location and neutral sheet labels", "location" not in info["source"]
          and "Source sheet 2" in info["data_quality_notes"][0], info["data_quality_notes"][0])
    check(p + "info: level counts 58/74/1", info["counts_by_code_level"] ==
          {"6-digit code": 58, "8-digit extension": 74, "Code range": 1}, info["counts_by_code_level"])
    check(p + "info: orphan parent surfaced", any("42384044" in n for n in info["data_quality_notes"]))

    err, r, _ = await call(session, "get_naics_code", {"code": "336414"})
    rec = r["record"]
    check(p + "get 336414: Core, score 98, Census URL", rec["basket"] == "Core" and rec["score"] == 98
          and rec["source_url"].startswith("https://www.census.gov/naics/"), {k: rec[k] for k in ("title", "basket", "score")})
    check(p + "get 336414: 8-digit children listed", {"33641401", "33641402", "33641403"} <= {c["code"] for c in r["children"]},
          [c["code"] for c in r["children"]])
    check(p + "get 336414: caveat present", bool(rec["caveat"]), rec["caveat"])

    err, r, _ = await call(session, "get_naics_code", {"code": "3364-14"})
    check(p + "get normalizes '3364-14'", not err and r["record"]["code"] == "336414")
    err, r, _ = await call(session, "get_naics_code", {"code": "33641401"})
    check(p + "get 8-digit resolves parent", not err and r["parent"]["code"] == "336414" and r["parent_in_reference"] is True)
    err, r, _ = await call(session, "get_naics_code", {"code": "92711001–06"})
    check(p + "get range record by its supplied code", not err and r["record"]["range_end"] == "92711006")
    err, r, _ = await call(session, "get_naics_code", {"code": "927110"})
    check(p + "range listed as child of 927110", not err and "92711001–06" in {c["code"] for c in r["children"]},
          [c["code"] for c in r["children"]])
    err, r, _ = await call(session, "get_naics_code", {"code": "42384044"})
    check(p + "get orphan reports parent missing", not err and r["parent_in_reference"] is False and r["parent"] is None)
    err, _, text = await call(session, "get_naics_code", {"code": "999999"})
    check(p + "get unknown code is a tool error", err and "not in the space-economy reference" in text, text)
    err, _, text = await call(session, "get_naics_code", {"code": "3364"})
    check(p + "get prefix gives hint, not silent success", err and "336414" in text, text[:200])
    err, _, text = await call(session, "get_naics_code", {"code": "abc"})
    check(p + "get non-numeric is a tool error", err, text)

    err, r, _ = await call(session, "search_naics_codes", {"query": "rocket engine"})
    check(p + "search 'rocket engine' finds propulsion", not err and "33641501" in {c["code"] for c in r["codes"]},
          [c["code"] for c in r["codes"]])
    err, r, _ = await call(session, "search_naics_codes", {"basket": "core"})
    check(p + "search basket=core (case-insensitive) -> 4", not err and r["total_matches"] == 4, [c["code"] for c in r["codes"]])
    err, r, _ = await call(session, "search_naics_codes", {"parent_code": "336415"})
    check(p + "search parent_code lists extensions", not err and r["total_matches"] >= 2
          and all(c["parent_code"] == "336415" for c in r["codes"]), [c["code"] for c in r["codes"]])
    err, r, _ = await call(session, "search_naics_codes", {"min_score": 90, "sort": "score"})
    scores = [c["score"] for c in r["codes"]]
    check(p + "search min_score=90 sorted desc", not err and scores and scores == sorted(scores, reverse=True)
          and min(scores) >= 90, scores)
    err, r, _ = await call(session, "search_naics_codes", {"selected_only": True})
    check(p + "search selected_only", not err and r["total_matches"] == info["selected_records"]
          and all(c["selected"] is True for c in r["codes"]), r["total_matches"])
    err, r, _ = await call(session, "search_naics_codes", {"code_level": "range"})
    check(p + "search code_level=range", not err and r["total_matches"] == 1)
    err, r, _ = await call(session, "search_naics_codes", {"limit": 200})
    check(p + "search no filters returns all 133", not err and r["total_matches"] == 133 and r["returned"] == 133)
    for bad, label in (({"basket": "bogus"}, "unknown basket"), ({"limit": 0}, "limit 0"),
                       ({"code_level": "7"}, "bad code_level"), ({"sort": "title"}, "bad sort")):
        err, _, text = await call(session, "search_naics_codes", bad)
        check(p + f"search {label} is a tool error", err, text[:160])

    err, r, _ = await call(session, "naics_basket_summary")
    names = [b["basket"] for b in r["baskets"]]
    check(p + "basket summary ordered Core first", not err and names[0] == "Core", names)
    check(p + "basket summary covers all scored rows", sum(b["code_count"] for b in r["baskets"]) == info["scored_records"])


def check_csv_round_trip(snapshot: dict):
    """Parse the CSV independently and rebuild every JSON record from it."""
    raw = CSV_PATH.read_bytes()
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    ints, lists = {"score", "naics_vintage"}, {"source_sheets"}

    def value(key, text):
        if text == "":
            return [] if key in lists else None
        if key in ints:
            return int(text)
        if key == "selected":
            return {"TRUE": True, "FALSE": False}[text]
        return text.split("; ") if key in lists else text

    rebuilt = [{k: value(k, v) for k, v in row.items() if not (k.startswith("range_") and v == "")} for row in rows]
    check("CSV is UTF-8 with BOM and has one row per record", raw.startswith(b"\xef\xbb\xbf")
          and len(rows) == len(snapshot["records"]), len(rows))
    check("CSV round-trips to the JSON records exactly", rebuilt == snapshot["records"],
          next((r["code"] for r, j in zip(rebuilt, snapshot["records"]) if r != j), None))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def run_http():
    port = free_port()
    env = {**os.environ, "NAICS_MCP_PORT": str(port)}
    proc = subprocess.Popen(["uv", "run", "--frozen", "--no-dev", "naics-code-reference-mcp-http"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                await asyncio.sleep(0.2)
        async with streamablehttp_client(f"http://127.0.0.1:{port}/mcp") as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()
                await exercise(session, "http")
    finally:
        proc.terminate()
        proc.wait(timeout=10)


async def main():
    config = json.loads((ROOT / "mcp.json").read_text())["mcpServers"]["naics-code-reference"]
    args = [a.replace("${PLUGIN_ROOT}", str(ROOT)) for a in config["args"]]
    params = StdioServerParameters(command=config["command"], args=args, cwd=str(ROOT))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as session:
            init = await session.initialize()
            check("[stdio] server name", init.serverInfo.name == "NAICS Code Reference", init.serverInfo.name)
            await exercise(session, "stdio")
    await run_http()

    workbook = os.environ.get("NAICS_WORKBOOK")
    if not workbook:
        results.append({"check": "snapshot matches source workbook", "passed": None,
                        "detail": "skipped: set NAICS_WORKBOOK to the workbook path to run"})
        print("SKIP  snapshot matches source workbook")
    else:
        drift = subprocess.run(["uv", "run", "--frozen", "python", "scripts/import_combined_sheet.py", "--check",
                                "--workbook", workbook], cwd=ROOT, capture_output=True, text=True)
        check("snapshot matches source workbook", drift.returncode == 0, (drift.stdout + drift.stderr).strip())

    snapshot = json.loads(SNAPSHOT.read_text())
    stale = subprocess.run(["uv", "run", "--frozen", "python", "scripts/export_csv.py", "--check"], cwd=ROOT,
                           capture_output=True, text=True)
    check("CSV export is current (scripts/export_csv.py --check)", stale.returncode == 0, (stale.stdout + stale.stderr).strip())
    check_csv_round_trip(snapshot)
    labels = {s for r in snapshot["records"] for s in r["source_sheets"]}
    check("snapshot uses neutral sheet labels only", labels == {"Source sheet 1", "Source sheet 2", "Source sheet 3"},
          sorted(labels))

    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    report = {
        "ran_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "git_head": git,
        "snapshot_sha256": hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest(),
        "workbook_sha256": snapshot["source"]["workbook_sha256"],
        "csv_sha256": hashlib.sha256(CSV_PATH.read_bytes()).hexdigest(),
        "passed": sum(r["passed"] is True for r in results),
        "failed": sum(r["passed"] is False for r in results),
        "skipped": sum(r["passed"] is None for r in results),
        "checks": results,
    }
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(f"\n{report['passed']} passed, {report['failed']} failed, {report['skipped']} skipped -> {ARTIFACT}")
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
