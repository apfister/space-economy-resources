"""End-to-end check: real MCP client -> real server process (stdio and streamable HTTP) -> vendored BEA client.

Run from mcp-servers/bea-economic-data:
    uv run --frozen python e2e/run_e2e.py [--out FILE]

Launches the server with the command in mcp.json, as plugin hosts do. Without BEA_API_KEY in the environment it
makes no network calls: every check ends before a request would leave the machine. With BEA_API_KEY set it adds
three live calls (the dataset list, a dataset search and one NIPA table). Writes artifacts/e2e-report.json (or
--out FILE) and exits non-zero if any check fails.

Failure modes this run checks for:
 1. The mcp.json command does not start the server (wrong script name, lockfile out of date under --frozen).
 2. Something writes to stdout and corrupts the stdio protocol: a banner, logging, or the vendored BEA client's
    print() notices, including output buffered while serving and flushed at exit, when stdout is the protocol again.
 3. The tool list drifts: a tool is missing, renamed or added, or loses its read-only annotations.
 4. A missing key is not reported clearly by every tool, or a host's unexpanded placeholder such as
    "${BEA_API_KEY}" is sent to BEA as if it were a key.
 5. A malformed parameters_json (not JSON, or JSON that is not an object) reaches BEA instead of failing with a
    clear message, or is reported as a missing key.
 6. The API key leaks into a tool result (the client's "Invalid API key: <key>" error) or into the server's log.
 7. Errors carry tracebacks or file paths instead of a plain message.
 8. The streamable HTTP entry point (bea-economic-data-mcp-http) does not start, /health does not answer, or it
    does not serve the same tools.
 9. Over HTTP, the request's bearer token is ignored, or a placeholder bearer token is used as a key.
Live only (BEA_API_KEY set):
10. BEA rejects the requests, or a result cannot be serialized (BEA's suppressed values become NaN; JSON has none).
11. Rows are not records, the source metadata names another dataset or keeps the key, or the key is in a result.
12. A call stalls: each must finish inside one connect plus one read timeout.
"""
import asyncio
import datetime as dt
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport

from bea_economic_data.net import CONNECT_TIMEOUT, READ_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else ROOT / "artifacts/e2e-report.json"
LIVE_KEY = (os.environ.get("BEA_API_KEY") or "").strip()
TOOLS = {"bea_get_data", "bea_list_datasets", "bea_search_datasets"}
FAKE_KEY = "E2E-FAKE-KEY-not-a-real-bea-key"  # not 36 characters, so the client refuses it before any request
PLACEHOLDER = "${BEA_API_KEY}"
SIGNUP_URL = "https://apps.bea.gov/api/signup/"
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
    spec = json.loads((ROOT / "mcp.json").read_text())["mcpServers"]["bea-economic-data"]
    return spec["command"], [arg.replace("${PLUGIN_ROOT}", str(ROOT)) for arg in spec["args"]]


def clean_error(text: str) -> bool:
    return "Traceback" not in text and "site-packages" not in text and 'File "' not in text


def is_credential_error(data) -> bool:
    return (isinstance(data, dict) and data.get("success") is False and data.get("requires_credential") == "BEA_API_KEY"
            and SIGNUP_URL in data.get("error", ""))


def raw_stdio_protocol():
    """Speak JSON-RPC to the server directly: every line it writes to stdout must be a protocol message.

    The tool call passes a parameter the BEA client does not know, so the client print()s a notice while serving,
    then refuses the fake key without a request."""
    command, args = server_command()
    stderr = tempfile.TemporaryFile(mode="w+")
    proc = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                            text=True, env={**HOST_ENV, "BEA_API_KEY": FAKE_KEY})
    watchdog = threading.Timer(180, proc.kill)
    watchdog.start()
    lines: list[str] = []
    started = time.monotonic()
    initialize_s = None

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
        initialize_s = round(time.monotonic() - started, 2)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        wait_for(2)
        send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "bea_get_data", "arguments": {
            "datasetname": "NIPA",
            "parameters_json": json.dumps({"TableName": "T10101", "Frequency": "A", "Year": "2022", "Bogus": "x"})}}})
        wait_for(3)
        proc.stdin.close()
        lines.extend(proc.stdout.readlines())
        proc.wait(timeout=30)
    finally:
        watchdog.cancel()
        if proc.poll() is None:
            proc.kill()
    stderr.seek(0)
    log = stderr.read()
    stderr.close()

    parsed = []
    for line in lines:
        try:
            parsed.append(json.loads(line))
        except ValueError:
            parsed.append(None)
    ids = {message.get("id") for message in parsed if isinstance(message, dict)}
    check("[raw stdio] server answers initialize, tools/list and tools/call", {1, 2, 3} <= ids,
          {"ids": sorted(i for i in ids if i), "initialize_s": initialize_s})
    check("[raw stdio] every stdout line is a JSON-RPC message, through shutdown",
          bool(parsed) and all(isinstance(m, dict) and m.get("jsonrpc") == "2.0" for m in parsed),
          [line[:120] for line, m in zip(lines, parsed) if not (isinstance(m, dict) and m.get("jsonrpc") == "2.0")])
    check("[raw stdio] the BEA client's notice goes to stderr", "not allowed in current query" in log)
    reply = next((m for m in parsed if isinstance(m, dict) and m.get("id") == 3), {})
    payload = (reply.get("result") or {}).get("structuredContent") or {}
    check("[raw stdio] a wrong-length key is refused with the key redacted",
          payload.get("success") is False and "Invalid API key: [REDACTED]" in payload.get("error", ""),
          payload.get("error"))
    check("[raw stdio] the key is not on stdout or in the server log",
          FAKE_KEY not in "".join(lines) and FAKE_KEY not in log)


async def call(client: Client, tool: str, args: dict, *, live: bool = False):
    started = time.monotonic()
    result = await client.call_tool(tool, args, raise_on_error=False)
    elapsed = round(time.monotonic() - started, 3)
    text = result.content[0].text if result.content else ""
    data = result.structured_content
    if data is None and text:
        try:
            data = json.loads(text)
        except ValueError:
            data = None
    calls.append({"tool": tool, "arguments": args, "live": live, "is_error": result.is_error, "elapsed_s": elapsed})
    return result.is_error, data, text, elapsed


async def exercise_tool_list(client: Client, p: str):
    tools = await client.list_tools()
    check(p + "exposes exactly the three tools", {t.name for t in tools} == TOOLS, sorted(t.name for t in tools))
    check(p + "all tools are read-only", all(t.annotations and t.annotations.read_only_hint
                                             and not t.annotations.destructive_hint for t in tools))


BAD_PARAMETERS = ["NIPA T10101 2022", "[1, 2]", '"T10101"']


async def exercise_no_key(client: Client):
    p = "[stdio, no key] "
    await exercise_tool_list(client, p)
    for tool in sorted(TOOLS):
        err, data, text, _ = await call(client, tool, {})
        check(p + f"{tool} reports the missing key and where to get one",
              not err and is_credential_error(data) and clean_error(text), data and data.get("error"))
    for bad in BAD_PARAMETERS:
        err, data, text, _ = await call(client, "bea_get_data", {"parameters_json": bad})
        check(p + f"parameters_json {bad!r} is refused before the key check",
              not err and data and data.get("success") is False and "requires_credential" not in data
              and "parameters_json must be a JSON object" in data.get("error", "") and clean_error(text),
              data and data.get("error"))
    err, data, _, _ = await call(client, "bea_get_data", {"parameters_json": ""})
    check(p + "an empty parameters_json falls back to the default NIPA query",
          is_credential_error(data) and data["query"].get("parameters") == {
              "TableName": "T10101", "Frequency": "A", "Year": "2022"}, data and data.get("query"))


async def exercise_placeholder(client: Client):
    err, data, _, _ = await call(client, "bea_list_datasets", {})
    check('[stdio, key "${BEA_API_KEY}"] an unexpanded placeholder counts as no key',
          not err and is_credential_error(data), data and data.get("error"))


async def exercise_live(client: Client):
    p = "[stdio live] "
    live_results = []
    err, data, text, elapsed = await call(client, "bea_list_datasets", {}, live=True)
    live_results.append(text)
    check(p + "dataset list finishes inside the time budget", elapsed < LIVE_BUDGET_SECONDS, elapsed)
    if not check(p + "dataset list succeeds", not err and data and data.get("success"), text[:300]):
        return
    names = {row.get("DatasetName") for row in data["datasets"]}
    samples["datasets"] = sorted(name for name in names if name)
    check(p + "dataset list includes NIPA and Regional", {"NIPA", "Regional"} <= names, samples["datasets"])

    err, data, text, elapsed = await call(client, "bea_search_datasets", {"search_term": "GDP"}, live=True)
    live_results.append(text)
    check(p + "dataset search finishes inside the time budget", elapsed < LIVE_BUDGET_SECONDS, elapsed)
    if check(p + "dataset search succeeds", not err and data and data.get("success"), text[:300]):
        samples["search_gdp"] = [row.get("DatasetName") for row in data["results"]]
        check(p + "every search result mentions GDP", data["count"] > 0 and all(
            "gdp" in json.dumps(row).lower() for row in data["results"]), samples["search_gdp"])

    args = {"datasetname": "NIPA",
            "parameters_json": json.dumps({"TableName": "T10101", "Frequency": "A", "Year": "2023,2024"})}
    err, data, text, elapsed = await call(client, "bea_get_data", args, live=True)
    live_results.append(text)
    check(p + "NIPA table finishes inside the time budget", elapsed < LIVE_BUDGET_SECONDS, elapsed)
    if check(p + "NIPA table succeeds", not err and data and data.get("success"), text[:300]):
        rows = data["rows"]
        meta = data["source_metadata"]
        samples["nipa"] = {"row_count": data["row_count"], "source_metadata": meta, "first_rows": [
            {key: row.get(key) for key in ("LineDescription", "TimePeriod", "DataValue")} for row in rows[:3]],
            "null_values": sum(1 for row in rows if row.get("DataValue") is None)}
        check(p + "rows are records with DataValue", rows and len(rows) == data["row_count"]
              and all(isinstance(row, dict) and "DataValue" in row for row in rows), data["row_count"])
        check(p + "source metadata names NIPA, annual, without the key",
              str(meta.get("dataset")).casefold() == "nipa" and meta.get("cadence") == "annual"
              and "userid" not in meta.get("request_parameters", {}), meta)
    check(p + "the key appears in no result", LIVE_KEY not in "".join(live_results))


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def exercise_http():
    port = free_port()
    stderr = tempfile.TemporaryFile(mode="w+")
    proc = subprocess.Popen(["uv", "run", "--directory", str(ROOT), "--frozen", "--no-dev",
                             "bea-economic-data-mcp-http"], env={**HOST_ENV, "BEA_MCP_PORT": str(port)},
                            stdout=subprocess.DEVNULL, stderr=stderr)
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                await asyncio.sleep(0.5)
        else:
            check("[http] server listens on BEA_MCP_PORT", False, port)
            return
        with urllib.request.urlopen(url + "/health", timeout=10) as response:
            check("[http] /health answers ok", response.status == 200 and response.read() == b"ok")
        async with Client(StreamableHttpTransport(url + "/mcp")) as client:
            await exercise_tool_list(client, "[http] ")
            err, data, _, _ = await call(client, "bea_list_datasets", {})
            check("[http, no bearer] reports the missing key", not err and is_credential_error(data))
        async with Client(StreamableHttpTransport(url + "/mcp",
                                                  headers={"Authorization": f"Bearer {FAKE_KEY}"})) as client:
            err, data, text, _ = await call(client, "bea_get_data", {})
            check("[http, bearer key] uses the bearer token as the key, redacted in the error",
                  not err and data and data.get("success") is False
                  and "Invalid API key: [REDACTED]" in data.get("error", "") and FAKE_KEY not in text,
                  data and data.get("error"))
        async with Client(StreamableHttpTransport(url + "/mcp",
                                                  headers={"Authorization": f"Bearer {PLACEHOLDER}"})) as client:
            err, data, _, _ = await call(client, "bea_search_datasets", {})
            check('[http, bearer "${BEA_API_KEY}"] an unexpanded placeholder counts as no key',
                  not err and is_credential_error(data), data and data.get("error"))
    finally:
        proc.terminate()
        proc.wait(timeout=30)
        stderr.seek(0)
        log = stderr.read()
        stderr.close()
    check("[http] the bearer key is not in the server log", FAKE_KEY not in log)


async def main():
    command, args = server_command()
    raw_stdio_protocol()
    async with Client(StdioTransport(command=command, args=args, env=HOST_ENV, cwd=str(ROOT))) as client:
        await exercise_no_key(client)
    async with Client(StdioTransport(command=command, args=args, env={**HOST_ENV, "BEA_API_KEY": PLACEHOLDER},
                                     cwd=str(ROOT))) as client:
        await exercise_placeholder(client)
    if LIVE_KEY:
        async with Client(StdioTransport(command=command, args=args, env={**HOST_ENV, "BEA_API_KEY": LIVE_KEY},
                                         cwd=str(ROOT))) as client:
            await exercise_live(client)
    await exercise_http()

    failed = [r for r in results if not r["passed"]]
    report = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "server": "bea-economic-data",
        "server_command": [command, *[arg.replace(str(ROOT), "${PLUGIN_ROOT}") for arg in args]],
        "mode": "live" if LIVE_KEY else "offline (BEA_API_KEY not set; no network calls)",
        "passed": len(results) - len(failed),
        "failed": len(failed),
        "checks": results,
        "calls": calls,
        "live_samples": samples,
    }
    text = json.dumps(report, indent=2, default=str) + "\n"
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(text.replace(LIVE_KEY, "[BEA_API_KEY]") if LIVE_KEY else text)
    print(f"\n{report['passed']}/{len(results)} checks passed; report: {ARTIFACT}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
