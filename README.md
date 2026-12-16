# Space economy resources

Reusable building blocks for researching the U.S. space economy with AI tools: six MCP servers that
read public data, and an agent skill that ties them together. Use them in any tool that supports
[MCP](https://modelcontextprotocol.io) servers or [Agent Skills](https://agentskills.io). The
repository is also a ready-made plugin for Claude Code, GitHub Copilot (CLI and VS Code), Codex and
Gemini CLI.

## What's here

| Building block | What it does | Needs |
| --- | --- | --- |
| [`samgov-space`](mcp-servers/samgov-space) MCP server | Searches and summarizes a bundled two-year extract of space-related SAM.gov contract notices: 4,945 space-technology and 4,784 space-context notices posted 2024-10-28 to 2026-10-27. Also searches the live SAM.gov API for newer notices. | Nothing for the extract; a SAM.gov API key for live search |
| [`spaceports`](mcp-servers/spaceports) MCP server | U.S. spaceport reference locations from the public USDOT BTS layer: filter, look up, find nearest sites and export GeoJSON. | Internet access |
| [`naics-code-reference`](mcp-servers/naics-code-reference) MCP server | 133 curated space-economy NAICS codes and ranges with basket, segment, score, rationale and caveats. Also available as a [CSV](mcp-servers/naics-code-reference/data/space-economy-naics-codes.csv). | Nothing |
| [`usaspending`](mcp-servers/usaspending) MCP server | Federal prime awards (contracts, grants, IDVs, loans, direct payments) and their reported subawards from USAspending.gov: search by keyword, agency, recipient, award number or dates, then read the full award. | Internet access |
| [`bea-economic-data`](mcp-servers/bea-economic-data) MCP server | GDP, personal income, and the national, industry, regional and international accounts from the Bureau of Economic Analysis API. | Internet access and a free BEA API key |
| [`sec-edgar`](mcp-servers/sec-edgar) MCP server | SEC EDGAR company lookup, full-text filing search, XBRL financials and insider filings, from the open-source us-gov-open-data-mcp server. | Node.js 22+ and internet access; SEC asks for your email |
| [`space-economy`](skills/space-economy/SKILL.md) skill | Tells an agent which tool to call, in what order, how to combine sources (such as NAICS codes into contract searches, or notices into award spending), and how to present results honestly. | The six servers |

The servers run on your machine. The five Python servers need
[uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches Python 3.11+ and the
locked dependencies on first start. sec-edgar has no code in this repository: it starts a pinned
release of the [us-gov-open-data-mcp](https://github.com/lzinga/us-gov-open-data-mcp) npm package
with `npx`, which needs [Node.js](https://nodejs.org/) 22 or later.

## Add it to your AI tool

Each plugin install below adds all six servers and the skill as one plugin named `space-economy`.
To add a single server instead, install `samgov-space`, `spaceports`, `naics-code-reference`,
`usaspending`, `bea-economic-data` or `sec-edgar` from the same marketplace. Pick either the bundle
or individual servers: installing both runs the servers twice.

### Claude Code

```text
/plugin marketplace add apfister/space-economy-resources
/plugin install space-economy@space-economy-resources
```

From a shell: `claude plugin marketplace add apfister/space-economy-resources`, then
`claude plugin install space-economy@space-economy-resources`.

### GitHub Copilot CLI

```sh
copilot plugin marketplace add apfister/space-economy-resources
copilot plugin install space-economy@space-economy-resources
```

### VS Code (GitHub Copilot)

Turn on the `chat.plugins.enabled` setting, then
[install the plugin](https://vscode.dev/redirect?url=vscode%3A%2F%2Fchat-plugin%2Finstall%3Fsource%3Dapfister%252Fspace-economy-resources%26plugin%3Dspace-economy),
or run **Chat: Install Plugin from Source** from the Command Palette and enter
`https://github.com/apfister/space-economy-resources`.

### Codex

```sh
codex plugin marketplace add apfister/space-economy-resources
codex plugin add space-economy@space-economy-resources
```

Codex doesn't pass environment variables to plugin servers. To use the live SAM.gov tools or the
BEA tools, or to send your email to SEC, also add those servers directly; see [API keys](#api-keys).

### Gemini CLI

```sh
gemini extensions install https://github.com/apfister/space-economy-resources
```

The install asks for three optional values: a SAM.gov API key, a BEA API key and your email for
SEC. Change one later with `gemini extensions config space-economy <variable>`, for example
`gemini extensions config space-economy BEA_API_KEY`.

### Claude Desktop, Cursor, Windsurf and other MCP clients

Clone the repository and copy the matching snippet from [`configs/`](configs), which also has
ready-made config for every tool above if you prefer to configure servers by hand. Any client that
can launch a stdio server can run
`uv run --directory <clone>/mcp-servers/<server> --frozen --no-dev <server>-mcp` for a Python server,
or `npx --yes --ignore-scripts us-gov-open-data-mcp@2026.10.8 --modules sec` for sec-edgar. Each
server also has an HTTP mode for clients that only connect to URLs.

### The skill on its own

```sh
npx skills add apfister/space-economy-resources --skill space-economy
```

It asks which of your agents to install the skill for. Or copy `skills/space-economy/` into your
tool's skills folder. The skill expects the six servers to be connected.

## API keys

Three servers read a variable from their environment. The other three need nothing.

| Variable | Server | What it's for | Where to get it |
| --- | --- | --- | --- |
| `SAM_API_KEY` | samgov-space | The four live tools: `search_space_opportunities`, `search_opportunities`, `get_opportunity` and `get_notice_description`. The bundled-extract tools work without it. | A personal public API key from your SAM.gov account (Account Details); see the [API guide](https://open.gsa.gov/api/get-opportunities-public-api/). Requests count against your account's quota. |
| `BEA_API_KEY` | bea-economic-data | Every BEA tool. | Free from [BEA's signup page](https://apps.bea.gov/api/signup/); BEA emails a 36-character key. |
| `SEC_CONTACT_EMAIL` | sec-edgar | Not a key. SEC's [fair access policy](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) asks automated tools to identify themselves, so the server sends this email with each request. The tools work without it, but SEC may block their requests. | Your own email |

How the variables get to the servers depends on the tool:

| Tool | Plugin or extension install | Hand-written config |
| --- | --- | --- |
| Claude Code | Inherited from the shell that started Claude Code | Inherited; [`claude-code.mcp.json`](configs/claude-code.mcp.json) also passes `${VAR:-}` |
| GitHub Copilot CLI | Inherited from the shell | [`copilot-cli.mcp-config.json`](configs/copilot-cli.mcp-config.json) passes `${VAR}`; sec-edgar inherits its variable |
| VS Code | Inherited from VS Code's environment, which includes variables exported in your shell profile | [`vscode.mcp.json`](configs/vscode.mcp.json) prompts once for each value and stores it securely |
| Codex | Not passed. Add the servers directly with `env_vars` from [`codex.config.toml`](configs/codex.config.toml) and turn off the plugin's copies, as that file shows | Same file |
| Gemini CLI | The extension settings above | [`gemini.settings.json`](configs/gemini.settings.json) passes `$VAR` |
| Claude Desktop | Not applicable | Paste the values into `env` in [`claude-desktop.json`](configs/claude-desktop.json); they are stored in plain text |
| Cursor, Windsurf | Not applicable | [`cursor-windsurf.mcp.json`](configs/cursor-windsurf.mcp.json) passes `${env:VAR}`; add your email to sec-edgar's `env` yourself |

To set the variables for one macOS or Linux zsh session without echoing the keys or saving them in
history, run this before starting the tool from the same terminal. Put your own email in place of
`you@example.com`, and leave out the lines you don't need.

```zsh
read -s 'SAM_API_KEY?SAM.gov API key: '; echo; export SAM_API_KEY
read -s 'BEA_API_KEY?BEA API key: '; echo; export BEA_API_KEY
export SEC_CONTACT_EMAIL=you@example.com
```

Restart the tool or reconnect the server after changing a value. For the two keys, an empty value or
an unexpanded placeholder such as `${SAM_API_KEY}` counts as no key. sec-edgar treats an empty email
as unset but would send an unexpanded placeholder to SEC as your email;
[`configs/README.md`](configs/README.md) explains how the snippets avoid that. Ask the agent to run
`samgov_status` to see whether a SAM.gov key is configured; it makes no request and never shows the
key. Don't commit keys or paste them into chat.

## Troubleshooting

- **A server fails to start the first time.** The first start downloads dependencies, and Python if
  needed, which can exceed short startup timeouts (Codex allows 10 seconds by default). Warm the
  caches once, then restart the tool: from a clone, run
  `uv sync --frozen --no-dev --directory mcp-servers/<server>` for each Python server, and run
  `npx --yes --ignore-scripts us-gov-open-data-mcp@2026.10.8 --version` for sec-edgar.
- **`uv` or `npx` not found, or `spawn uv ENOENT`.** Apps started from a dock or launcher may not
  see your shell's `PATH`. In hand-written config, replace `uv` or `npx` with the full path from
  `which uv` or `which npx` (macOS, Linux) or `where uv` or `where npx` (Windows). If sec-edgar then
  fails with `env: node: No such file or directory`, see [`configs/README.md`](configs/README.md).
  Plugin installs need `uv`, `npx` and `node` on the `PATH` the tool sees.
- **sec-edgar doesn't start.** It needs Node.js 22 or later; check with `node --version`.
- **SEC refuses requests.** SEC may block requests that don't identify you. Set
  `SEC_CONTACT_EMAIL`; see [API keys](#api-keys).
- **Tools appear twice.** Remove either the `space-economy` bundle or the individual server plugins.
- **Install fails to clone the repository.** If the repository is private, hosts clone it with your
  Git credentials. Check that `git clone https://github.com/apfister/space-economy-resources` works
  in a terminal, or sign in to GitHub in the tool.

## Repository layout

```text
plugin.json, mcp.json            Portable Agent Plugins manifest (Copilot CLI, VS Code)
.claude-plugin/                  Claude Code plugin manifest and the marketplace for all hosts
.agents/plugins/marketplace.json Codex marketplace
gemini-extension.json            Gemini CLI extension manifest
skills/space-economy/            The agent skill
mcp-servers/<server>/            Each Python server: package, uv.lock, tests, README, its own plugin manifests
mcp-servers/sec-edgar/           Plugin manifests that start the pinned npm package, README and E2E check
configs/                         Hand-written config snippets for each tool
```

## Test and change

Each server's README lists its tests, which run from that server's folder.

When you change a Python server, bump its version in `pyproject.toml`, both plugin manifests in its
folder and its entry in `.claude-plugin/marketplace.json`. To move sec-edgar to a newer release of
its npm package, see [its README](mcp-servers/sec-edgar/README.md#update-the-version), then bump
its plugin manifests and marketplace entry the same way. When you change the bundle, bump
`plugin.json`, `.claude-plugin/plugin.json`, `gemini-extension.json`, the `space-economy` entry in
`.claude-plugin/marketplace.json` and `metadata.version` in the skill.

## Data sources

- Contract notices: the public SAM.gov Contract Opportunities bulk extract and the
  [SAM.gov Get Opportunities API](https://open.gsa.gov/api/get-opportunities-public-api/). This is
  an independent connector, not a GSA product.
- Spaceports: the USDOT Bureau of Transportation Statistics National Transportation Atlas Database
  spaceport layer, compiled from FAA information. Not an FAA or USDOT product.
- NAICS codes: a curated draft analyst list built on Census NAICS definitions. Baskets and scores
  are judgment calls, not an official Census definition, and 8-digit extensions are not official
  NAICS codes.
- Federal awards: the public [USAspending.gov API](https://api.usaspending.gov/), run by the U.S.
  Department of the Treasury. An independent connector, not a Treasury product.
- Economic data: the [BEA Data API](https://apps.bea.gov/api/). This product uses the Bureau of
  Economic Analysis (BEA) Data API but is not endorsed or certified by BEA.
- Company filings: [SEC EDGAR](https://www.sec.gov/edgar/search/), through the open-source
  [us-gov-open-data-mcp](https://github.com/lzinga/us-gov-open-data-mcp) server (MIT license). Not
  an SEC product.
