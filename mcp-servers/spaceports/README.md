# US Spaceports MCP server

Search and map U.S. spaceport reference locations from the public USDOT Bureau of Transportation Statistics (BTS) National Transportation Atlas Database. BTS compiled the layer using FAA spaceport information. This is an independent integration, not an FAA or USDOT product.

The server runs locally, makes read-only HTTPS requests, and needs no API key. Python 3.11 or newer and [uv](https://docs.astral.sh/uv/getting-started/installation/) are required. Dependency versions are recorded in `uv.lock`; first use downloads dependencies from PyPI.

To add it to an AI tool, see the [repository README](../../README.md). This folder is also a standalone plugin named `spaceports`.

## Tools

| Tool | Purpose |
|---|---|
| `spaceports_source_info` | Read the source schema, publication context, dates, and limitations |
| `list_spaceports` | Filter by state, name, launch type, or source license category |
| `get_spaceport` | Retrieve a site by its source object ID, with its original attributes |
| `nearby_spaceports` | Find sites near coordinates, with optional distance and result limits |
| `spaceports_geojson` | Return map-ready GeoJSON with longitude/latitude coordinates |

State filters accept full names or postal abbreviations. Other filters match case-insensitive substrings. All supplied filters are combined. Filtering is local; user input is never inserted into an ArcGIS SQL query. Nearest-site search takes coordinates, not city names; an assistant must obtain coordinates separately if needed. Distances are great-circle kilometers, not driving distances.

The GeoJSON tool returns data for the caller to save or map; it does not write a file itself. Missing coordinates remain unknown. Nearby searches exclude those records and report the count; GeoJSON retains them with null geometry.

## Run or test locally

From this folder. These commands work in macOS, Linux, Windows PowerShell, and WSL when Python and uv are on PATH:

```text
uv sync --frozen
uv run --frozen python -m unittest discover -s tests -v
uv run --frozen --no-dev spaceports-mcp
uv run --frozen --no-dev spaceports-mcp-http
```

`spaceports-mcp` starts the MCP stdio server and waits for a client; stop it with Ctrl+C. `spaceports-mcp-http` serves streamable HTTP at `http://127.0.0.1:8765/mcp`; `SPACEPORTS_MCP_HOST` and `SPACEPORTS_MCP_PORT` change the address.

Run the opt-in live protocol smoke test separately:

```text
uv run --frozen python scripts/smoke_live.py
```

This launches the server using `mcp.json`, performs the MCP handshake, discovers all five tools, checks read-only annotations and structured results, calls every tool against BTS, and confirms that invalid input produces an MCP error. It prints a JSON verification report. Unit tests use saved public response fixtures and do not need network access after dependencies are installed. Test fixtures are never used as a runtime data fallback.

## Example requests

- List the spaceports in Texas and show the source dates.
- Find reference sites within 300 km of latitude 34.73, longitude -86.59.
- Return GeoJSON for vertical launch sites in Florida.
- Show the address and raw source fields for a site returned by list_spaceports.

For a direct call, `nearby_spaceports` accepts:

```json
{"latitude":34.73,"longitude":-86.59,"radius_km":300,"limit":10}
```

## Data and interpretation

**This layer is a reference inventory, not a current licensing or launch-activity feed.** On October 28, 2026, the public endpoint returned 20 facilities. Its description stated a compilation date of August 8, 2023, and its metadata reported a data edit timestamp of May 27, 2025. An edit timestamp does not establish that every record was reverified then. Each result includes a fresh retrieval time, the compilation date when available, and the layer edit date.

The fields `License` and `Launch_Type` are preserved as source categories. An FAA label does not prove that a license is currently active; a spaceport listing does not establish launch cadence, commercial activity, new investment, or future economic growth. For present licensing questions, consult current FAA records. The server supplies a link to FAA spaceports information but does not independently verify authorization.

The inventory includes federal and private facilities. Sites can be co-located, so facility counts are not distinct regional-cluster counts. Proposed or newly established sites may be absent. Records remain at the site level; nearby-site results do not establish county or metropolitan-area membership.

There is no silent cache or offline fallback. HTTP failures, ArcGIS error payloads inside HTTP 200 responses, missing required fields, and incomplete pagination fail explicitly. The server accepts no caller-selected URL or file path, performs only fixed-endpoint GET requests, and returns upstream text as source material rather than instructions.

## Sources

- [BTS Spaceports REST layer and data dictionary link](https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/NTAD_Spaceports/FeatureServer/0)
- [FAA Spaceports by State](https://www.faa.gov/space/spaceports_by_state)
- [ArcGIS query operation](https://developers.arcgis.com/rest/services-reference/enterprise/query-feature-service-layer/)
- [MCP Python SDK v1 documentation](https://py.sdk.modelcontextprotocol.io/v1/)

The BTS layer identifies itself as a U.S. government work available for unrestricted public use. The lockfile pins the MCP Python SDK v1 maintenance line to avoid an unreviewed major-version migration.
