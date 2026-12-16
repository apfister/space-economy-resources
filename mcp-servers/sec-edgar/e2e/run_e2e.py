"""End-to-end check: MCP client -> the SEC EDGAR server process, launched the way plugin hosts launch it.

Run from mcp-servers/sec-edgar, with Node.js 22+ and Python 3.9+ on PATH (no other dependencies):
    python3 e2e/run_e2e.py [--out FILE]

Starts the server with the command in mcp.json and speaks JSON-RPC to it over stdio. It sends no SEC requests;
the first run downloads the pinned npm package. Writes artifacts/e2e-report.json (or --out FILE) and exits
non-zero if any check fails.

Failure modes this run checks for:
 1. Node.js is missing or older than 22, which the package requires.
 2. The mcp.json command does not start the server, or starts a version other than the pin (an unpublished pin,
    wrong npx flags, another install shadowing it).
 3. The Claude Code manifest launches something different from mcp.json (another pin or module list).
 4. Something other than protocol messages reaches stdout (npm notices, a banner), through shutdown.
 5. --modules sec stops limiting the server: other APIs' tools appear, or SEC tools are renamed or missing.
 6. The SEC tools lose their read-only annotations.
 7. The server does not start without SEC_CONTACT_EMAIL. It should start, and warn on the first SEC request.
 8. Started in a folder that has a .env file, the server's dotenv loader logs to stdout. dotenv/config is quiet
    by default, but the package's dependencies are not locked, so a later dotenv release could change that.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else ROOT / "artifacts/e2e-report.json"
SEC_TOOLS = {"sec_company_search", "sec_filing_search", "sec_company_financials", "sec_company_concept",
             "sec_concept_across_companies", "sec_insider_filings"}
SHARED_TOOLS = {"clear_cache", "code_mode"}
HOST_ENV = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}

results = []
report = {}


def check(name, ok, detail=None):
    results.append({"check": name, "passed": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return bool(ok)


def node_version():
    try:
        out = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except OSError:
        out = ""
    report["node_version"] = out or None
    match = re.match(r"v(\d+)\.", out)
    return check("Node.js 22 or later is on PATH", match and int(match.group(1)) >= 22, out or "node not found")


def manifests():
    spec = json.loads((ROOT / "mcp.json").read_text())["mcpServers"]["sec-edgar"]
    claude = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())["mcpServers"]["sec-edgar"]
    check("Claude Code manifest launches the same command as mcp.json",
          (claude["command"], claude["args"]) == (spec["command"], spec["args"]), {"claude": claude, "mcp": spec})
    pin = next((arg.split("@", 1)[1] for arg in spec["args"] if arg.startswith("us-gov-open-data-mcp@")), None)
    return spec["command"], spec["args"], pin


def serve(command, args, cwd):
    proc = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, env=HOST_ENV, cwd=str(cwd))
    watchdog = threading.Timer(300, proc.kill)
    watchdog.daemon = True
    watchdog.start()
    lines = []
    replies = {}
    started = time.monotonic()

    def send(message):
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    def wait_for(request_id):
        while line := proc.stdout.readline():
            lines.append(line)
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("id") == request_id:
                replies[request_id] = message
                return

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "0"}}})
        wait_for(1)
        report.setdefault("initialize_s", round(time.monotonic() - started, 2))
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        wait_for(2)
        proc.stdin.close()
        lines.extend(proc.stdout.readlines())
        proc.wait(timeout=30)
    except (BrokenPipeError, subprocess.TimeoutExpired):
        pass
    finally:
        watchdog.cancel()
        if proc.poll() is None:
            proc.kill()
    return lines, replies


def main():
    command, args, pin = manifests()
    if node_version():
        lines, replies = serve(command, args, ROOT)
        info = (replies.get(1) or {}).get("result", {}).get("serverInfo") or {}
        report["server_info"] = info
        check("server starts without SEC_CONTACT_EMAIL and answers initialize and tools/list",
              {1, 2} <= set(replies), sorted(replies))
        check("server reports the pinned package version", pin and info.get("version") == pin,
              {"pin": pin, "reported": info.get("version")})
        bad = [line[:120] for line in lines if not _is_jsonrpc(line)]
        check("every stdout line is a JSON-RPC message, through shutdown", lines and not bad, bad)
        tools = (replies.get(2) or {}).get("result", {}).get("tools") or []
        names = {tool["name"] for tool in tools}
        report["tools"] = [{"name": tool["name"], "read_only": (tool.get("annotations") or {}).get("readOnlyHint"),
                            "description": tool.get("description")} for tool in tools]
        check("tools are the six SEC tools plus clear_cache and code_mode", names == SEC_TOOLS | SHARED_TOOLS,
              sorted(names))
        check("SEC tools are read-only", SEC_TOOLS <= names and all(
            (tool.get("annotations") or {}).get("readOnlyHint") is True for tool in tools if tool["name"] in SEC_TOOLS))
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, ".env").write_text("E2E_CANARY=1\n")
            lines, replies = serve(command, args, folder)
        bad = [line[:120] for line in lines if not _is_jsonrpc(line)]
        check("started in a folder with a .env file, stdout still carries only JSON-RPC",
              {1, 2} <= set(replies) and not bad, {"replies": sorted(replies), "non_protocol": bad})

    failed = [r for r in results if not r["passed"]]
    output = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "server": "sec-edgar",
        "server_command": [command, *args],
        "sec_requests": 0,
        "passed": len(results) - len(failed),
        "failed": len(failed),
        "checks": results,
        **report,
    }
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(output, indent=2) + "\n")
    print(f"\n{output['passed']}/{len(results)} checks passed; report: {ARTIFACT}")
    sys.exit(1 if failed else 0)


def _is_jsonrpc(line):
    try:
        message = json.loads(line)
    except ValueError:
        return False
    return isinstance(message, dict) and message.get("jsonrpc") == "2.0"


if __name__ == "__main__":
    main()
