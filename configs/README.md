# Configuration snippets

Use these to configure the servers by hand instead of installing the plugin. Clone the repository,
replace `/ABSOLUTE/PATH/TO/space-economy-resources` with the clone's location, and merge the servers
you want into your tool's configuration file. On Windows, write the path with forward slashes, for
example `C:/Users/you/space-economy-resources`.

| File | Tool | Where it goes | How `SAM_API_KEY` reaches samgov-space |
| --- | --- | --- | --- |
| [`claude-desktop.json`](claude-desktop.json) | Claude Desktop | **Settings > Developer > Edit Config** (`claude_desktop_config.json`) | Paste the key between the quotes, or leave it empty. Stored in plain text. |
| [`claude-code.mcp.json`](claude-code.mcp.json) | Claude Code | `.mcp.json` in a project, or add each server with `claude mcp add` | `${SAM_API_KEY:-}` expands from the environment Claude Code started in |
| [`copilot-cli.mcp-config.json`](copilot-cli.mcp-config.json) | GitHub Copilot CLI | `~/.copilot/mcp-config.json` | `${SAM_API_KEY}` expands from the environment Copilot started in |
| [`vscode.mcp.json`](vscode.mcp.json) | VS Code | `.vscode/mcp.json` in a workspace, or **MCP: Open User Configuration** | VS Code prompts once and stores the key securely |
| [`cursor-windsurf.mcp.json`](cursor-windsurf.mcp.json) | Cursor, Windsurf | Cursor: `~/.cursor/mcp.json` or `.cursor/mcp.json`. Windsurf: `~/.codeium/windsurf/mcp_config.json` | `${env:SAM_API_KEY}` |
| [`gemini.settings.json`](gemini.settings.json) | Gemini CLI | `~/.gemini/settings.json` or `.gemini/settings.json` | `$SAM_API_KEY` |
| [`codex.config.toml`](codex.config.toml) | Codex | `~/.codex/config.toml` | `env_vars = ["SAM_API_KEY"]` |

Only the live samgov-space tools use the key. Without one they return a configuration error, and
every other tool still works. An empty value or an unexpanded placeholder counts as no key. See
[SAM.gov API key](../README.md#samgov-api-key) for how to get one.

Apps started from a dock or launcher may not find `uv` (for example `spawn uv ENOENT`). Replace
`"uv"` with the full path from `which uv` (macOS, Linux) or `where uv` (Windows).

## Other clients

Any MCP client that can launch a stdio server can run:

```sh
uv run --directory /ABSOLUTE/PATH/TO/space-economy-resources/mcp-servers/<server> --frozen --no-dev <stdio script>
```

| Server | stdio script | HTTP script | Default HTTP endpoint | Address variables |
| --- | --- | --- | --- | --- |
| samgov-space | `samgov-space-mcp` | `samgov-space-mcp-http` | `http://127.0.0.1:8767/mcp` | `SAMGOV_MCP_HOST`, `SAMGOV_MCP_PORT` |
| spaceports | `spaceports-mcp` | `spaceports-mcp-http` | `http://127.0.0.1:8765/mcp` | `SPACEPORTS_MCP_HOST`, `SPACEPORTS_MCP_PORT` |
| naics-code-reference | `naics-code-reference-mcp` | `naics-code-reference-mcp-http` | `http://127.0.0.1:8766/mcp` | `NAICS_MCP_HOST`, `NAICS_MCP_PORT` |

For clients that only connect to URLs, start the HTTP script with the same `uv run` command and point
the client at the endpoint (streamable HTTP). The HTTP servers have no authentication, so keep them
on `127.0.0.1`.

To run a server without cloning, use `uvx`:

```sh
uvx --from "git+https://github.com/apfister/space-economy-resources#subdirectory=mcp-servers/samgov-space" samgov-space-mcp
```

`uvx` resolves the newest dependency versions that `pyproject.toml` allows instead of the versions
locked in `uv.lock`.
