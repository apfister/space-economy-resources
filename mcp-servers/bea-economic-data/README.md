# BEA Economic Data MCP server

Read-only MCP server over the public [Bureau of Economic Analysis API](https://apps.bea.gov/api/): GDP,
personal income, and the national, industry, regional and international accounts. Needs a free BEA API key.

This product uses the Bureau of Economic Analysis (BEA) Data API but is not endorsed or certified by BEA.

To add it to an AI tool, see the [repository README](../../README.md). This folder is also a standalone
plugin named `bea-economic-data`.

## Tools

| Tool | Purpose |
|---|---|
| `bea_list_datasets` | BEA datasets with their descriptions |
| `bea_search_datasets` | Datasets whose name or description contains a term, such as `GDP` or `income` |
| `bea_get_data` | Rows from one table of a dataset, with the request parameters BEA echoed back |

`bea_get_data` takes the dataset name and a JSON object of that dataset's parameters:

| Dataset | Example `parameters_json` |
|---|---|
| `NIPA` (national accounts) | `{"TableName": "T10101", "Frequency": "A", "Year": "2023,2024"}` |
| `Regional` (states, counties, metro areas) | `{"TableName": "SAINC1", "LineCode": "3", "GeoFips": "STATE", "Year": "2023"}` |

The [BEA API user guide](https://apps.bea.gov/api/_pdf/bea_web_service_api_user_guide.pdf) lists every
dataset's parameters and values.

- Keep requests narrow: one table, a few years, specific areas. A whole table over every year can be very large.
- Rows come back as records. Values BEA suppresses or does not publish, such as `(D)` and `(NA)`, are `null`.
- The client stays under BEA's limits (100 requests, 30 errors and 100 MB per minute; going over blocks the
  key for an hour). It spaces requests, and after a failed request it waits 60 seconds before the next one.

## BEA API key

Register at <https://apps.bea.gov/api/signup/>; BEA emails a 36-character key. Set it as `BEA_API_KEY` where
your AI tool starts this server; the [repository README](../../README.md#api-keys) shows how for each tool.
Over streamable HTTP, the server also accepts the key as `Authorization: Bearer <key>` on each request.

## Run

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/getting-started/installation/). From this folder:

```sh
uv sync --frozen
uv run --frozen --no-dev bea-economic-data-mcp        # stdio
uv run --frozen --no-dev bea-economic-data-mcp-http   # streamable HTTP at http://127.0.0.1:8769/mcp
```

`BEA_MCP_HOST` and `BEA_MCP_PORT` change the HTTP address; `/health` answers `ok`. The first start installs
pandas and numpy, which can take a minute.

## Verify

```sh
uv run --frozen python e2e/run_e2e.py
```

Starts the real server over stdio and HTTP with the command in `mcp.json`. Without `BEA_API_KEY` it makes no
network calls: it checks that stdout carries only protocol messages, that a missing key or malformed parameters
fail with a plain message, that keys never appear in results or logs, and that the HTTP server reads bearer
tokens. With `BEA_API_KEY` set it adds three live calls: the dataset list, a search and one NIPA table. It
writes `artifacts/e2e-report.json` (or `--out FILE`). The failure modes it covers are listed at the top of
`e2e/run_e2e.py`.

## Origin

Ported from a BEA plugin (0.2.0). The BEA client in `src/bea_economic_data/beaapi/` is public domain; see
[NOTICE](NOTICE). Changes from the original server:

- Tools are named `bea_get_data`, `bea_list_datasets` and `bea_search_datasets` (were `get_data`,
  `get_data_set_list` and `search_metadata`).
- Results are JSON objects rather than JSON text, `bea_get_data` rows are records rather than column maps, and
  suppressed values are `null` rather than `NaN`, which is not valid JSON.
- `parameters_json` that is not a JSON object fails with a clear message, and a host's unexpanded placeholder
  such as `${BEA_API_KEY}` counts as a missing key.
- Notices the BEA client prints no longer reach the protocol stream when the server exits.
- Connections try IPv4 first with a 5 second connect and a 60 second read timeout; the original had none.
- Read-only tool annotations, server instructions, and packaging as a standalone plugin.
