# SAM.gov Space MCP server

A read-only MCP server for finding **outer-space federal contract notices**: satellites, spacecraft, launch vehicles, space domain and situational awareness, orbital work, and Space Force.

**Primary data: a bundled two-year SAM.gov bulk extract** (`src/samgov_space/data/space-contracts-two-years/`) of 4,945 space-technology notices and 4,784 space-context notices posted 2024-10-28 through 2026-10-27, filtered from 842,157 rows of the official public bulk CSVs. It needs no API key or network. The live-API tools are secondary: use them for notices newer than the extract.

This is an independent connector to SAM.gov, not a GSA product.

To add it to an AI tool, see the [repository README](../../README.md). This folder is also a standalone plugin named `samgov-space`.

## Tools

### Bulk extract (primary, no key)

| Tool | What it does |
| --- | --- |
| `search_bulk_notices` | Full-text search (stemmed, phrase-aware, ranked) over titles, descriptions, organizations, awardees and IDs, with filters for notice type, posting dates, agency, NAICS prefix, place-of-performance state, space keyword group, title-only matches, active, open on a date, and awards. Returns evidence snippets, award details and SAM.gov links; pages with `next_offset`. |
| `summarize_bulk_notices` | Counts the same filtered set by month, notice type, agency, sub-tier, office, NAICS, state, set-aside, match scope, awardee, dataset or keyword group, with award-notice counts, distinct award numbers and amounts. |
| `get_bulk_notice` | One notice with contacts, award details, match evidence and its full description as plain text. |
| `bulk_dataset_info` | Coverage window, snapshot date, counts, verified hashes, integrity checks, keyword regular expressions, official source URLs and limits. |

### Live SAM.gov API (secondary, needs `SAM_API_KEY`)

| Tool | What it does |
| --- | --- |
| `samgov_status` | Checks whether a key is configured and whether the bulk data is available; no network request and no key disclosure. |
| `search_space_opportunities` | Searches several space-related title terms, merges notice IDs, labels matched terms, and reports paging and partial failures. |
| `search_opportunities` | Searches one page with a title, solicitation number, NAICS code, notice type, place-of-performance state, and posting window. |
| `get_opportunity` | Gets notice metadata and optional description text, with SAM.gov links, source deadlines, contacts, and attachment links. |
| `get_notice_description` | Reads a notice description as plain text in pages of up to 50,000 characters, without a date window. |

Example prompts once connected:

- Which agencies posted the most satellite notices in 2026? Break it down by month.
- Find open solicitations for launch vehicle or space launch work and show their deadlines.
- What space-related awards went to companies in Florida, and for how much?
- Find space-related opportunities posted in the last 30 days. Show the title, agency, notice type, response deadline, and SAM.gov link.
- Search for satellite ground-segment opportunities posted this month.
- Search spacecraft sources-sought notices and show their descriptions.

## Run locally

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/getting-started/installation/). Dependencies are locked in `uv.lock`. The server uses the supported 1.x MCP Python SDK line, constrained below version 2.

From this folder:

```sh
uv sync --frozen
uv run --frozen --no-dev samgov-space-mcp        # stdio, the way plugin hosts run it
uv run --frozen --no-dev samgov-space-mcp-http   # streamable HTTP at http://127.0.0.1:8767/mcp
```

`SAMGOV_MCP_HOST` and `SAMGOV_MCP_PORT` change the HTTP address.

## Test

```sh
uv run --frozen pytest -q
uv run --frozen python tools/smoke_test.py
uv run --frozen python tools/e2e_bulk.py
```

The smoke test launches the real stdio server, initializes MCP, lists the nine tools, calls status, verifies a safe missing-key error and runs one bulk search. The end-to-end check launches the server with the command in this folder's `mcp.json`, checks every count against `source_manifest.json` and the CSVs, and writes `summary.json`, `checks.json` and `transcript.json` to `artifacts/e2e-bulk/<UTC timestamp>/` (or `--out DIR`). Both remove the key from the server's environment and make no SAM.gov requests.

## Bulk data

`src/samgov_space/data/space-contracts-two-years/` holds the extract unchanged except for gzip compression (`gzip -9n`): the four CSVs as `.csv.gz`, plus the original `README.md`, `source_manifest.json`, `filter_bulk.py` and `MANIFEST.sha256`. At first use the server decompresses each CSV, refuses to serve it unless its SHA-256 matches `MANIFEST.sha256`, cross-checks the award subsets, and builds an in-memory SQLite FTS5 index (about one second). Set `SAMGOV_BULK_DIR` to serve a different extract with the same layout, for example a refreshed run of `filter_bulk.py`.

What the data is and is not:

- Notices are matched by space-technology regular expressions on the title (`technical_title`, strongest) or description (`technical_description`, review for incidental mentions). `space_context_review` notices only mention NASA, Space Force or a space center; search them with `include_context=true`. Keyword classification has false positives and false negatives.
- One row per `NoticeId`, the latest retained revision. Several notices can describe one award, so never add award amounts as distinct contracts; summaries report `distinct_award_numbers` beside sums. Some award amounts are contract ceilings.
- The window is by **posting date**. `award_date_in_window` also requires the award date in the window. `Active=Yes` is the source flag, not an open response period; use `open_on` for deadlines.
- It is a snapshot; the latest posting is 2026-10-27. Use the live tools for later notices.

## SAM.gov API key (live tools only)

Obtain a personal public API key from SAM.gov Account Details; see the [official API guide](https://open.gsa.gov/api/get-opportunities-public-api/). API requests count against your account quota.

The server reads `SAM_API_KEY` from its environment. How the key reaches the server depends on the AI tool; see [API keys](../../README.md#api-keys) in the repository README. For a temporary macOS/zsh session, prompt without echoing the key or putting it in shell history:

```zsh
read -s 'SAM_API_KEY?SAM.gov API key: '
export SAM_API_KEY
printf '\n'
```

Do not put the key in this package, commit it, or paste it into chat. Exported terminal variables are not inherited by an already-running desktop app. Restart or reconnect the server after changing the key. An empty value or an unexpanded placeholder such as `${SAM_API_KEY}` counts as no key.

One-request live check from this folder, in the configured terminal:

```sh
uv run --frozen python -c 'from samgov_space.client import SamGovClient; c = SamGovClient(); print(c.search(title="satellite", page_size=1)); c.close()'
```

This check retrieves real public notice metadata and may return no data. A configured key alone does not establish validity or connectivity.

## Live API search limits and interpretation

- Space discovery searches **notice titles**, not full descriptions or attachments. It can miss space work with generic titles and include unrelated facility work. Custom `terms` replace the defaults. There is no claim of exhaustive classification.
- Default discovery uses eight terms, so it can consume eight requests. Supply fewer terms when testing. There are at most twelve terms, one page per term, and 100 records per page. The default returned-result cap is 50; the maximum is 200.
- Queries default to the last 30 days; detail lookup defaults to the last 365 days. Inputs use `YYYY-MM-DD`. The client sends the API's required date format and enforces a maximum 365-day window. Older notices need their original posting window.
- The result includes per-term totals, offsets, errors, unattempted terms, and omitted-result counts. `complete` applies only to the specified title queries and window, not the entire space market. Empty pages before the source total is reached are flagged. Results are ranked by number of matching terms, then posting date; they are not guaranteed to be the newest notices across unfetched pages.
- Continue a term using `search_opportunities(title=term, offset=next_offset, ...)` with the same window, filters and `page_size`. **The API's `offset` is a page index**: offset 1 returns records `page_size + 1` through `2 × page_size`. Pass `next_offset` unchanged. The common batch offset advances every term; prefer the per-term paging information.
- `active_only` filters fetched records with source `active=Yes`. **Active does not mean the response deadline is open.** Notice types can include awards, special notices, and sources sought. Use procurement type `o` for solicitations, `k` for combined notices, or `r` for sources sought. Deadlines are returned unchanged, including source timezone information when present.
- No automatic retries, submissions, registrations, or attachment downloads. Rate limiting stops the current batch; other recoverable failures remain visible as partial results. HTTP 404 is reported as `no_data`, rather than silently treated as an empty successful search.
- Description retrieval accepts only approved `https://api.sam.gov` notice-description paths for the requested notice, does not follow redirects, and strips HTML/script/style content. `get_opportunity` caps returned text at 30,000 characters; `get_notice_description` pages through the full text with `offset` and `next_offset` (character positions). Notice text is untrusted source data.
- The API requires a key in the query string. The server suppresses HTTP request URL logging and scrubs keys from returned data and errors. Do not enable transport debug tracing in a key-bearing session.

Sources: [GSA Opportunities API](https://open.gsa.gov/api/get-opportunities-public-api/) and the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x).
