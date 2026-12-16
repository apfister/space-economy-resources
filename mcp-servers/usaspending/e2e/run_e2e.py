"""End-to-end check: real MCP client -> real server process (stdio and streamable HTTP) -> live USAspending.gov API.

Run from mcp-servers/usaspending:
    uv run --frozen python e2e/run_e2e.py [--offline] [--out FILE]

Launches the server with the command in mcp.json, as plugin hosts do. --offline skips the three live API calls
(one search, one award, one subaward page). Writes artifacts/e2e-report.json (or --out FILE) and exits non-zero
if any check fails.

Failure modes this run checks for:
 1. The mcp.json command does not start the server (wrong script name, lockfile out of date under --frozen).
 2. Something writes to stdout and corrupts the stdio protocol (a banner, logging, a stray print).
 3. The tool list drifts: a tool is missing, renamed or added, or loses its read-only annotations.
 4. Bad input reaches the network instead of failing with a clear message: page 0, limit 101, an unknown
    category, a malformed date, a start date after the end date, an empty or dot award ID.
 5. Errors carry tracebacks or file paths instead of a plain message.
 6. The streamable HTTP entry point (usaspending-mcp-http) does not start or does not serve the same tools.
 7. USAspending rejects the search payload (a renamed field, a sort field missing from fields, wrong award codes).
 8. Search rows lack generated_internal_id or contract codes, are not sorted by amount, or source_url is not
    the award's public page.
 9. next_page is missing on a full page.
10. An ID from search does not open its award (quoting or path errors), or opens a different award.
11. The subaward request is rejected, or returns a different prime award or an unexpected shape.
12. Calls stall on networks that advertise IPv6 but drop it: each live call must finish inside one connect plus
    one read timeout. Trying IPv6 first would spend a full timeout on each IPv6 address before IPv4.
"""
import asyncio
import datetime as dt
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport

from usaspending_mcp.federal_http import CONNECT_TIMEOUT, READ_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else ROOT / "artifacts/e2e-report.json"
OFFLINE = "--offline" in sys.argv
TOOLS = {"search_usaspending_awards", "get_usaspending_award", "list_usaspending_subawards"}
AWARD_PAGE = "https://www.usaspending.gov/award/"
LIVE_BUDGET_SECONDS = CONNECT_TIMEOUT + READ_TIMEOUT + 5
HOST_ENV = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}

results: list[dict] = []
calls: list[dict] = []
samples: dict = {}


def check(name: str, ok, detail=None) -> bool:
    results.append({"check": name, "passed": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return bool(ok)


def server_command() -> tuple[str, list[str]]:
    spec = json.loads((ROOT / "mcp.json").read_text())["mcpServers"]["usaspending"]
    return spec["command"], [arg.replace("${PLUGIN_ROOT}", str(ROOT)) for arg in spec["args"]]


def clean_error(text: str) -> bool:
    return "Traceback" not in text and "site-packages" not in text and 'File "' not in text


def raw_stdio_protocol():
    """Speak JSON-RPC to the server directly: every line it writes to stdout must be a protocol message."""
    command, args = server_command()
    proc = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, env=HOST_ENV)
    watchdog = threading.Timer(180, proc.kill)
    watchdog.start()
    lines: list[str] = []

    def send(message: dict):
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    def wait_for(request_id: int):
        while line := proc.stdout.readline():
            lines.append(line)
            try:
                if json.loads(line).get("id") == request_id:
                    return
            except ValueError:
                continue

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "0"}}})
        wait_for(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        wait_for(2)
        send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "search_usaspending_awards", "arguments": {"page": 0}}})
        wait_for(3)
        proc.stdin.close()
        lines.extend(proc.stdout.readlines())
        proc.wait(timeout=30)
    finally:
        watchdog.cancel()
        if proc.poll() is None:
            proc.kill()

    parsed = []
    for line in lines:
        try:
            parsed.append(json.loads(line))
        except ValueError:
            parsed.append(None)
    ids = {message.get("id") for message in parsed if isinstance(message, dict)}
    check("[raw stdio] server answers initialize, tools/list and tools/call", {1, 2, 3} <= ids,
          sorted(i for i in ids if i))
    check("[raw stdio] every stdout line is a JSON-RPC message",
          bool(parsed) and all(isinstance(m, dict) and m.get("jsonrpc") == "2.0" for m in parsed),
          [line[:120] for line, m in zip(lines, parsed) if not (isinstance(m, dict) and m.get("jsonrpc") == "2.0")])


async def call(client: Client, tool: str, args: dict, *, live: bool = False):
    started = time.monotonic()
    result = await client.call_tool(tool, args, raise_on_error=False)
    elapsed = round(time.monotonic() - started, 3)
    text = result.content[0].text if result.content else ""
    calls.append({"tool": tool, "arguments": args, "live": live, "is_error": result.is_error, "elapsed_s": elapsed})
    return result.is_error, result.structured_content, text, elapsed


BAD_INPUTS = [
    ("search_usaspending_awards", {"page": 0}, "Use page 1 or greater"),
    ("search_usaspending_awards", {"limit": 101}, "Use page 1 or greater"),
    ("search_usaspending_awards", {"category": "satellites"}, "contracts"),
    ("search_usaspending_awards", {"start_date": "2026/12/01"}, "Use YYYY-MM-DD"),
    ("search_usaspending_awards", {"start_date": "2026-12-01", "end_date": "2026-11-01"}, "on or before the end date"),
    ("get_usaspending_award", {"award_id": "  "}, "generated_internal_id"),
    ("get_usaspending_award", {"award_id": ".."}, "generated_internal_id"),
    ("list_usaspending_subawards", {"award_id": "."}, "generated_internal_id"),
    ("list_usaspending_subawards", {"award_id": "CONT_AWD_X", "limit": 0}, "Use page 1 or greater"),
]


async def exercise_contract(client: Client, transport: str):
    p = f"[{transport}] "
    tools = await client.list_tools()
    check(p + "exposes exactly the three tools", {t.name for t in tools} == TOOLS, sorted(t.name for t in tools))
    check(p + "all tools are read-only", all(t.annotations and t.annotations.read_only_hint
                                             and not t.annotations.destructive_hint for t in tools))
    for tool, args, expected in BAD_INPUTS if transport == "stdio" else BAD_INPUTS[:1]:
        err, _, text, elapsed = await call(client, tool, args)
        check(p + f"{tool} {json.dumps(args)} is refused with a clear message",
              err and expected in text and clean_error(text), {"message": text, "elapsed_s": elapsed})


async def exercise_live(client: Client):
    p = "[stdio live] "
    err, data, text, elapsed = await call(client, "search_usaspending_awards",
                                          {"keyword": "satellite", "limit": 3}, live=True)
    check(p + "search finishes inside the time budget", elapsed < LIVE_BUDGET_SECONDS, elapsed)
    if not check(p + "search succeeds", not err and data, None if not err else text):
        return
    rows = data["results"]
    samples["search"] = {key: data[key] for key in ("page", "next_page", "category", "messages")}
    samples["search"]["results"] = [{key: row.get(key) for key in (
        "Award ID", "generated_internal_id", "Recipient Name", "Awarding Agency", "Award Amount", "NAICS", "PSC",
        "source_url")} for row in rows]
    check(p + "search returns a full page of contracts", len(rows) == 3 and data["category"] == "contracts", len(rows))
    check(p + "next_page is 2 on a full first page", data["next_page"] == 2, data["next_page"])
    check(p + "every row has generated_internal_id and its public award page",
          rows and all(row.get("generated_internal_id") and
                       row["source_url"] == AWARD_PAGE + quote(row["generated_internal_id"], safe="") for row in rows))
    amounts = [row.get("Award Amount") or 0 for row in rows]
    check(p + "rows are sorted by award amount, largest first", amounts == sorted(amounts, reverse=True), amounts)
    check(p + "contract rows include NAICS and PSC", rows and all("NAICS" in row and "PSC" in row for row in rows))
    if not rows:
        return

    award_id = rows[0]["generated_internal_id"]
    err, data, text, elapsed = await call(client, "get_usaspending_award", {"award_id": award_id}, live=True)
    check(p + "award lookup finishes inside the time budget", elapsed < LIVE_BUDGET_SECONDS, elapsed)
    if not check(p + "award lookup succeeds", not err and data, None if not err else text):
        return
    award = data["award"]
    samples["award"] = {"source_url": data["source_url"], **{key: award.get(key) for key in (
        "generated_unique_award_id", "piid", "category", "type_description", "total_obligation", "subaward_count",
        "total_subaward_amount")}, "recipient_name": (award.get("recipient") or {}).get("recipient_name")}
    check(p + "award lookup opens the award from search", award.get("generated_unique_award_id") == award_id,
          award.get("generated_unique_award_id"))
    check(p + "award source_url is its public page", data["source_url"] == AWARD_PAGE + quote(award_id, safe=""))

    err, data, text, elapsed = await call(client, "list_usaspending_subawards", {"award_id": award_id, "limit": 3},
                                          live=True)
    check(p + "subaward listing finishes inside the time budget", elapsed < LIVE_BUDGET_SECONDS, elapsed)
    if not check(p + "subaward listing succeeds", not err and data, None if not err else text):
        return
    subawards = data["results"]
    samples["subawards"] = {"count_returned": len(subawards), "page": data["page"], "next_page": data["next_page"],
                            "first": subawards[0] if subawards else None}
    check(p + "subaward listing is for the same prime award and page 1",
          data["prime_award_id"] == award_id and data["page"] == 1, {"prime_award_id": data["prime_award_id"]})
    check(p + "subaward listing returns at most the limit", isinstance(subawards, list) and len(subawards) <= 3)
    reported = award.get("subaward_count")
    check(p + "subaward rows appear when the award reports subawards",
          not reported or bool(subawards), {"subaward_count": reported, "returned": len(subawards)})


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def exercise_http():
    port = free_port()
    proc = subprocess.Popen(["uv", "run", "--directory", str(ROOT), "--frozen", "--no-dev", "usaspending-mcp-http"],
                            env={**HOST_ENV, "USASPENDING_MCP_PORT": str(port)},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                await asyncio.sleep(0.5)
        else:
            check("[http] server listens on USASPENDING_MCP_PORT", False, port)
            return
        async with Client(StreamableHttpTransport(f"http://127.0.0.1:{port}/mcp")) as client:
            await exercise_contract(client, "http")
    finally:
        proc.terminate()
        proc.wait(timeout=30)


async def main():
    command, args = server_command()
    raw_stdio_protocol()
    async with Client(StdioTransport(command=command, args=args, env=HOST_ENV, cwd=str(ROOT))) as client:
        await exercise_contract(client, "stdio")
        if not OFFLINE:
            await exercise_live(client)
    await exercise_http()

    failed = [r for r in results if not r["passed"]]
    report = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "server": "usaspending",
        "server_command": [command, *[arg.replace(str(ROOT), "${PLUGIN_ROOT}") for arg in args]],
        "mode": "offline" if OFFLINE else "live",
        "passed": len(results) - len(failed),
        "failed": len(failed),
        "checks": results,
        "calls": calls,
        "live_samples": samples,
    }
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(report, indent=2, default=str) + "\n")
    print(f"\n{report['passed']}/{len(results)} checks passed; report: {ARTIFACT}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
