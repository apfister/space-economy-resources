# USAspending Awards MCP server

Read-only MCP server over the public [USAspending.gov API](https://api.usaspending.gov/docs/endpoints):
federal prime awards (contracts, grants, IDVs, loans, direct payments) and the subawards reported under them.
No API key is needed.

To add it to an AI tool, see the [repository README](../../README.md). This folder is also a standalone
plugin named `usaspending`.

## Tools

| Tool | Purpose |
|---|---|
| `search_usaspending_awards` | Find prime awards by keyword, category, top-tier awarding agency, recipient, award number (PIID, FAIN or URI) or date range. Sorted by award amount, largest first |
| `get_usaspending_award` | Full award record from a search row's `generated_internal_id` |
| `list_usaspending_subawards` | Reported subawards under a prime award, newest first |

- Search covers one category at a time (default `contracts`) and the past year unless you pass
  `start_date`/`end_date` as `YYYY-MM-DD`. USAspending search starts at 2007-10-01.
- Contract and IDV rows include NAICS and PSC codes. Every row and record has a `source_url` to its public
  award page.
- Pages start at 1 with up to 100 rows. Pass `next_page` back as `page` for more; it is `null` on the last page.
- Keep reported subaward amounts separate from prime award obligations. Prime recipients report them, and
  they are paid out of the prime award, so adding them to prime obligations counts the same dollars twice.

## Run

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/getting-started/installation/). From this folder:

```sh
uv sync --frozen
uv run --frozen --no-dev usaspending-mcp        # stdio
uv run --frozen --no-dev usaspending-mcp-http   # streamable HTTP at http://127.0.0.1:8768/mcp
```

`USASPENDING_MCP_HOST` and `USASPENDING_MCP_PORT` change the HTTP address.

## Verify

```sh
uv run --frozen python e2e/run_e2e.py             # includes three live USAspending calls
uv run --frozen python e2e/run_e2e.py --offline   # no network
```

Starts the real server over stdio and HTTP with the command in `mcp.json`. It checks that stdout carries only
protocol messages, that bad input fails with a plain message before any request is sent, and (when online) that
a search result opens its award and subaward listing. It writes `artifacts/e2e-report.json` (or `--out FILE`).
The failure modes it covers are listed at the top of `e2e/run_e2e.py`.

## Origin

Ported from the USAspending part of a federal-awards plugin (0.2.1). The SAM.gov tools from that plugin were
merged into [`samgov-space`](../samgov-space). Changes from the original:

- Connections try IPv4 first with a 5 second connect timeout, so networks that advertise IPv6 but drop it do not
  stall each request.
- The read timeout is 40 seconds instead of 25, because USAspending lookups have taken 15 seconds or more.
- A neutral User-Agent, read-only tool annotations, and a clearer error for malformed dates.
- Packaged as a standalone plugin with a streamable HTTP entry point.
