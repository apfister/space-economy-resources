# NAICS Code Reference MCP server

Read-only MCP server over a curated space-economy NAICS code list: the **Combined Sheet** of the
`NAICS Codes for Space Economy.xlsx` workbook. 133 codes and ranges (58 six-digit, 74 eight-digit
extensions, 1 range) with basket, segment, score, relevance, rationale, caveat, example companies and
Census source URL.

The workbook is snapshotted into `src/naics_code_reference/data/combined_sheet.json`, so the server
runs offline. The same records are exported to [`data/space-economy-naics-codes.csv`](data/space-economy-naics-codes.csv)
for spreadsheet and BI users.

To add it to an AI tool, see the [repository README](../../README.md). This folder is also a standalone
plugin named `naics-code-reference`.

## Tools

| Tool | Purpose |
|---|---|
| `naics_reference_info` | Source, snapshot date, counts, allowed basket/segment values, data-quality notes |
| `search_naics_codes` | Filter by words, basket, segment, code level, min score, selected, parent code |
| `get_naics_code` | Full record plus parent and 8-digit children |
| `naics_basket_summary` | Scored codes grouped by basket → segment |

Baskets and scores are a draft analyst judgment (`draft-v0.1`), not an official Census definition.
8-digit extensions are not official NAICS codes.

## Run

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/getting-started/installation/). From this folder:

```sh
uv sync --frozen
uv run --frozen --no-dev naics-code-reference-mcp        # stdio
uv run --frozen --no-dev naics-code-reference-mcp-http   # streamable HTTP at http://127.0.0.1:8766/mcp
```

`NAICS_MCP_HOST` and `NAICS_MCP_PORT` change the HTTP address.

## Refresh from the workbook

```sh
uv run --frozen python scripts/import_combined_sheet.py --workbook "/path/to/NAICS Codes for Space Economy.xlsx"          # rewrite the snapshot
uv run --frozen python scripts/import_combined_sheet.py --workbook "/path/to/NAICS Codes for Space Economy.xlsx" --check  # exit 1 if the workbook has drifted
uv run --frozen python scripts/export_csv.py           # regenerate the CSV from the snapshot
uv run --frozen python scripts/export_csv.py --check   # exit 1 if the CSV is stale
```

The importer only reads the workbook. It fails on missing columns, duplicate codes, or a row count that
differs from the sheet's stated total. It never records the workbook's location and replaces sheet names
that identify people with neutral labels.

## Verify

```sh
uv run --frozen python e2e/run_e2e.py
```

Starts the real server over stdio and HTTP with the command in `mcp.json`, calls every tool (including
error cases), checks the CSV export against the JSON snapshot, and writes `artifacts/e2e-report.json`
(or `--out FILE`). Set `NAICS_WORKBOOK` to the workbook path to also check the snapshot for drift.
