# Space economy resources

Reusable building blocks for researching the U.S. space economy with AI tools: three read-only MCP
servers and an agent skill that ties them together. Use them in any tool that supports
[MCP](https://modelcontextprotocol.io) servers or [Agent Skills](https://agentskills.io). The
repository is also a ready-made plugin for Claude Code, GitHub Copilot (CLI and VS Code), Codex and
Gemini CLI.

## What's here

| Building block | What it does | Needs |
| --- | --- | --- |
| [`samgov-space`](mcp-servers/samgov-space) MCP server | Searches and summarizes a bundled two-year extract of space-related SAM.gov contract notices: 4,945 space-technology and 4,784 space-context notices posted 2024-10-28 to 2026-10-27. Also searches the live SAM.gov API for newer notices. | Nothing for the extract; a SAM.gov API key for live search |
| [`spaceports`](mcp-servers/spaceports) MCP server | U.S. spaceport reference locations from the public USDOT BTS layer: filter, look up, find nearest sites and export GeoJSON. | Internet access |
| [`naics-code-reference`](mcp-servers/naics-code-reference) MCP server | 133 curated space-economy NAICS codes and ranges with basket, segment, score, rationale and caveats. Also available as a [CSV](mcp-servers/naics-code-reference/data/space-economy-naics-codes.csv). | Nothing |
| [`space-economy`](skills/space-economy/SKILL.md) skill | Tells an agent which tool to call, in what order, how to chain NAICS codes into contract searches, and how to present results honestly. | The three servers |

The servers are Python packages that run locally and only read data. They need
[uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches Python 3.11+ and the
locked dependencies on first start.

## Add it to your AI tool

Each plugin install below adds all three servers and the skill as one plugin named `space-economy`.
To add a single server instead, install `samgov-space`, `spaceports` or `naics-code-reference` from
the same marketplace. Pick either the bundle or individual servers: installing both runs the servers
twice.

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

Codex doesn't pass environment variables to plugin servers. To use the live SAM.gov tools, also add
samgov-space directly; see [SAM.gov API key](#samgov-api-key).

### Gemini CLI

```sh
gemini extensions install https://github.com/apfister/space-economy-resources
```

The install asks for an optional SAM.gov API key. Change it later with
`gemini extensions config space-economy SAM_API_KEY`.

### Claude Desktop, Cursor, Windsurf and other MCP clients

Clone the repository and copy the matching snippet from [`configs/`](configs), which also has
ready-made config for every tool above if you prefer to configure servers by hand. Any client that
can launch a stdio server can run
`uv run --directory <clone>/mcp-servers/<server> --frozen --no-dev <server>-mcp`. Each server also
has an HTTP mode for clients that only connect to URLs.

### The skill on its own

```sh
npx skills add apfister/space-economy-resources --skill space-economy
```

It asks which of your agents to install the skill for. Or copy `skills/space-economy/` into your
tool's skills folder. The skill expects the three servers to be connected.

## SAM.gov API key

Only three live samgov-space tools need a key: `search_space_opportunities`, `search_opportunities`
and `get_opportunity`. Everything else works without one. Get a personal public API key from your
SAM.gov account (Account Details); see the
[API guide](https://open.gsa.gov/api/get-opportunities-public-api/). Requests count against your
account's quota.

The server reads `SAM_API_KEY` from its environment. How the variable gets there depends on the tool:

| Tool | Plugin or extension install | Hand-written config |
| --- | --- | --- |
| Claude Code | Inherited from the shell that started Claude Code | Inherited; [`claude-code.mcp.json`](configs/claude-code.mcp.json) also passes `${SAM_API_KEY:-}` |
| GitHub Copilot CLI | Inherited from the shell | [`copilot-cli.mcp-config.json`](configs/copilot-cli.mcp-config.json) passes `${SAM_API_KEY}` |
| VS Code | Inherited from VS Code's environment, which includes variables exported in your shell profile | [`vscode.mcp.json`](configs/vscode.mcp.json) prompts once and stores the key securely |
| Codex | Not passed. Add samgov-space with `env_vars = ["SAM_API_KEY"]` from [`codex.config.toml`](configs/codex.config.toml) and turn off the plugin's copy, as that file shows | Same file |
| Gemini CLI | The extension setting above | [`gemini.settings.json`](configs/gemini.settings.json) passes `$SAM_API_KEY` |
| Claude Desktop | Not applicable | Paste the key into `env` in [`claude-desktop.json`](configs/claude-desktop.json); it is stored in plain text |
| Cursor, Windsurf | Not applicable | [`cursor-windsurf.mcp.json`](configs/cursor-windsurf.mcp.json) passes `${env:SAM_API_KEY}` |

To set the key for one macOS or Linux zsh session without echoing it or saving it in history, run
this before starting the tool from the same terminal:

```zsh
read -s 'SAM_API_KEY?SAM.gov API key: '
export SAM_API_KEY
```

Restart the tool or reconnect the server after changing the key. An empty value or an unexpanded
placeholder such as `${SAM_API_KEY}` counts as no key. Ask the agent to run `samgov_status` to see
whether a key is configured; it makes no request and never shows the key. Don't commit the key or
paste it into chat.

## Troubleshooting

- **A server fails to start the first time.** The first start downloads dependencies, and Python if
  needed, which can exceed short startup timeouts (Codex allows 10 seconds by default). Warm uv's
  cache once from a clone, then restart the tool:
  `uv sync --frozen --no-dev --directory mcp-servers/<server>` for each server.
- **`uv` not found, or `spawn uv ENOENT`.** Apps started from a dock or launcher may not see your
  shell's `PATH`. In hand-written config, replace `uv` with the full path from `which uv` (macOS,
  Linux) or `where uv` (Windows). Plugin installs need `uv` on the `PATH` the tool sees.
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
mcp-servers/<server>/            Each server: Python package, uv.lock, tests, README, its own plugin manifests
configs/                         Hand-written config snippets for each tool
```

## Test and change

Each server's README lists its tests, which run from that server's folder.

When you change a server, bump its version in `pyproject.toml`, both plugin manifests in its folder
and its entry in `.claude-plugin/marketplace.json`. When you change the bundle, bump `plugin.json`,
`.claude-plugin/plugin.json`, `gemini-extension.json`, the `space-economy` entry in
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
