# Configuration snippets

Use these to configure the servers by hand instead of installing the plugin. Clone the repository,
replace `/ABSOLUTE/PATH/TO/space-economy-resources` with the clone's location, and merge the servers
you want into your tool's configuration file. On Windows, write the path with forward slashes, for
example `C:/Users/you/space-economy-resources`.

| File | Tool | Where it goes | How the keys reach the servers |
| --- | --- | --- | --- |
| [`claude-desktop.json`](claude-desktop.json) | Claude Desktop | **Settings > Developer > Edit Config** (`claude_desktop_config.json`) | Paste each value between its quotes, or leave it empty. Stored in plain text. |
| [`claude-code.mcp.json`](claude-code.mcp.json) | Claude Code | `.mcp.json` in a project, or add each server with `claude mcp add` | `${VAR:-}` expands from the environment Claude Code started in |
| [`copilot-cli.mcp-config.json`](copilot-cli.mcp-config.json) | GitHub Copilot CLI | `~/.copilot/mcp-config.json` | `${VAR}` expands from the environment Copilot started in. sec-edgar has no `env` entry and inherits `SEC_CONTACT_EMAIL` from that environment. |
| [`vscode.mcp.json`](vscode.mcp.json) | VS Code | `.vscode/mcp.json` in a workspace, or **MCP: Open User Configuration** | VS Code prompts once for each value and stores it securely |
| [`cursor-windsurf.mcp.json`](cursor-windsurf.mcp.json) | Cursor, Windsurf | Cursor: `~/.cursor/mcp.json` or `.cursor/mcp.json`. Windsurf: `~/.codeium/windsurf/mcp_config.json` | `${env:VAR}`. sec-edgar has no `env` entry: add `"env": {"SEC_CONTACT_EMAIL": "<your email>"}` to it. |
| [`gemini.settings.json`](gemini.settings.json) | Gemini CLI | `~/.gemini/settings.json` or `.gemini/settings.json` | `$VAR` expands when Gemini loads its settings |
| [`codex.config.toml`](codex.config.toml) | Codex | `~/.codex/config.toml` | `env_vars` lists the variables Codex passes from its environment |

Three servers read a variable, and each works with it unset except as noted:

| Variable | Server | Without it |
| --- | --- | --- |
| `SAM_API_KEY` | samgov-space | The live tools return a configuration error; the bundled-extract tools still work. |
| `BEA_API_KEY` | bea-economic-data | Every tool returns a configuration error with the free signup link. |
| `SEC_CONTACT_EMAIL` | sec-edgar | The tools work, but SEC may block requests that don't identify you. |

The other servers need nothing. For the two keys, an empty value or an unexpanded placeholder such as
`${SAM_API_KEY}` counts as unset. sec-edgar treats an empty value as unset, but it would send an unexpanded
placeholder to SEC as your contact. That is why its Copilot CLI and Cursor/Windsurf entries have no `env`: those
tools may pass an unset `${VAR}` through as written. See [API keys](../README.md#api-keys) for how to get each one.

Apps started from a dock or launcher may not find `uv` or `npx` (for example `spawn uv ENOENT`). Replace
`"uv"` or `"npx"` with the full path from `which uv` or `which npx` (macOS, Linux) or `where uv` or `where npx`
(Windows). `npx` also needs `node` on the server's `PATH`: if sec-edgar fails with
`env: node: No such file or directory`, add `"PATH"` to its `env` with the folder from `dirname "$(which node)"`
first, for example `"PATH": "/opt/homebrew/bin:/usr/bin:/bin"`. sec-edgar needs Node.js 22 or later.

## Other clients

Any MCP client that can launch a stdio server can run the Python servers with:

```sh
uv run --directory /ABSOLUTE/PATH/TO/space-economy-resources/mcp-servers/<server> --frozen --no-dev <stdio script>
```

| Server | stdio script | HTTP script | Default HTTP endpoint | Address variables |
| --- | --- | --- | --- | --- |
| samgov-space | `samgov-space-mcp` | `samgov-space-mcp-http` | `http://127.0.0.1:8767/mcp` | `SAMGOV_MCP_HOST`, `SAMGOV_MCP_PORT` |
| spaceports | `spaceports-mcp` | `spaceports-mcp-http` | `http://127.0.0.1:8765/mcp` | `SPACEPORTS_MCP_HOST`, `SPACEPORTS_MCP_PORT` |
| naics-code-reference | `naics-code-reference-mcp` | `naics-code-reference-mcp-http` | `http://127.0.0.1:8766/mcp` | `NAICS_MCP_HOST`, `NAICS_MCP_PORT` |
| usaspending | `usaspending-mcp` | `usaspending-mcp-http` | `http://127.0.0.1:8768/mcp` | `USASPENDING_MCP_HOST`, `USASPENDING_MCP_PORT` |
| bea-economic-data | `bea-economic-data-mcp` | `bea-economic-data-mcp-http` | `http://127.0.0.1:8769/mcp` | `BEA_MCP_HOST`, `BEA_MCP_PORT` |

For clients that only connect to URLs, start the HTTP script with the same `uv run` command and point
the client at the endpoint (streamable HTTP). The HTTP servers have no authentication, so keep them
on `127.0.0.1`.

sec-edgar is an npm package rather than a script in this repository. Start it from any folder with
`npx --yes --ignore-scripts us-gov-open-data-mcp@2026.10.8 --modules sec`; its
[README](../mcp-servers/sec-edgar/README.md#run) shows how to serve it over HTTP.

To run a server without cloning, use `uvx`:

```sh
uvx --from "git+https://github.com/apfister/space-economy-resources#subdirectory=mcp-servers/samgov-space" samgov-space-mcp
```

`uvx` resolves the newest dependency versions that `pyproject.toml` allows instead of the versions
locked in `uv.lock`.
