# SEC EDGAR MCP server

Read-only access to [SEC EDGAR](https://www.sec.gov/edgar/search/): company lookup, full-text filing search,
XBRL financials and insider filings. This runs the open-source
[us-gov-open-data-mcp](https://github.com/lzinga/us-gov-open-data-mcp) server (MIT), version 2026.10.8, with
only its SEC module loaded. No API key is needed.

To add it to an AI tool, see the [repository README](../../README.md). This folder is also a standalone
plugin named `sec-edgar`. It contains no server code: its manifests start the published npm package with `npx`.

## Tools

| Tool | Purpose |
|---|---|
| `sec_company_search` | A company by ticker, name or CIK: tickers, SIC code, state and recent filings |
| `sec_filing_search` | Full-text search across EDGAR filings by keyword, company or form type |
| `sec_company_financials` | Standardized XBRL financials, such as revenue, net income and assets, from 10-K and 10-Q filings |
| `sec_company_concept` | The reported history of one XBRL concept for one company, such as quarterly revenue |
| `sec_concept_across_companies` | One XBRL concept for every filer in one period, such as revenue for `CY2023` |
| `sec_insider_filings` | Form 4 insider filings (or Forms 3 and 5) for a company, newest first |
| `code_mode` | Calls another tool and runs a short JavaScript script over its output in a sandbox, so only the fields you need come back |
| `clear_cache` | Deletes this server's cached SEC responses |

The package adds `code_mode` and `clear_cache` to every module it loads. All the tools are read-only except
`clear_cache`, which only deletes the local cache.

## SEC contact email

SEC's [fair access policy](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)
asks automated tools to identify themselves. Set `SEC_CONTACT_EMAIL` to your own email where your AI tool starts
this server, and the server sends it in the User-Agent of each SEC request. The
[repository README](../../README.md#api-keys) shows how for each tool. Without it the server still starts,
writes a warning to stderr at the first SEC request, and SEC may block its requests.

The server treats an empty value as unset, but not an unexpanded placeholder: if your tool passes an unset
`${SEC_CONTACT_EMAIL}` through as written, the server sends that text to SEC as your contact. In a tool that does
this, leave `SEC_CONTACT_EMAIL` out of the server's config so the server inherits it, or write your email in
directly.

At startup the server also reads a `.env` file in the folder it starts in, without overriding variables that are
already set.

## Limits and caching

- The server keeps to SEC's limit of 10 requests per second.
- Responses are cached in `$XDG_CACHE_HOME/us-gov-open-data-mcp`, or `~/.cache/us-gov-open-data-mcp` when
  `XDG_CACHE_HOME` is not set. `clear_cache` empties it.

## Run

Requires [Node.js](https://nodejs.org/) 22 or later. From any folder:

```sh
npx --yes --ignore-scripts us-gov-open-data-mcp@2026.10.8 --modules sec
```

The first start downloads the package and about 150 dependencies into the npm cache, which can take a minute;
later starts take about a second. `--ignore-scripts` stops packages from running install scripts, which none of
them need.

For clients that only connect to URLs, add `--transport httpStream --port 8770` to serve streamable HTTP at
`http://127.0.0.1:8770/mcp`. Without `--port` (or `MCP_PORT`) it uses port 8080. It listens only on
`127.0.0.1` unless `MCP_HOST` names another address, which it refuses unless `MCP_AUTH_TOKEN` is set; clients then
send `Authorization: Bearer <token>`.

## Why only the SEC module

The federal-awards plugin this came from started the package with all 42 of its APIs in discovery mode, where the
model sees four tools and searches for the one it needs. Here SAM.gov, USAspending and BEA have their own servers,
and the eight SEC tools are few enough to list directly, so the model calls them without a search step. To add
another of the package's APIs, add its name to `--modules`, such as `--modules sec,fred`; some need their own key.
See the [package README](https://github.com/lzinga/us-gov-open-data-mcp#readme).

## Update the version

The version is pinned wherever the package is named. To move to a newer release, find every place with
`grep -rn us-gov-open-data-mcp@` from the repository root, change the version, and run the check below. Only the
package version is pinned: npm resolves its dependencies within the package's ranges when it first downloads it.

## Verify

```sh
python3 e2e/run_e2e.py
```

Needs Node.js 22+ and Python 3.9+, nothing else. It starts the server with the command in `mcp.json` and makes no
SEC requests. It checks that the server starts without `SEC_CONTACT_EMAIL`, reports the pinned version, offers
exactly the eight tools above with the SEC tools read-only, and keeps stdout to protocol messages, including when
started in a folder that has a `.env` file. It writes `artifacts/e2e-report.json` (or `--out FILE`). The failure
modes it covers are listed at the top of `e2e/run_e2e.py`.
