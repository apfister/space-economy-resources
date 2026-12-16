---
name: space-economy
description: Research the U.S. space economy with three read-only MCP servers - SAM.gov space contract notices (samgov-space), U.S. spaceport locations (spaceports) and a space-economy NAICS code reference (naics-code-reference). Use when asked about space-related federal contracts, solicitations, awards or agencies; spaceports and launch sites; or which NAICS industry codes cover space activity. Covers which tool to call, in what order, and how to present results honestly.
compatibility: Needs the samgov-space, spaceports and naics-code-reference MCP servers from github.com/apfister/space-economy-resources (uv and Python 3.11+). spaceports needs internet access; live SAM.gov tools also need SAM_API_KEY.
metadata:
  source: https://github.com/apfister/space-economy-resources
  version: "0.1.0"
---

# Space economy research

Ground every answer in tool results. Cite the source links the tools return. Say clearly when a
tool fails, returns nothing, or returns partial results; never fill gaps from memory.

Hosts may prefix tool names (for example `mcp__samgov-space__search_bulk_notices`); match on the
base names below. If a server is not connected, say which one is missing and what it would have
answered, instead of guessing.

## Tool choice

### Federal contract notices (samgov-space)
- Use the **bulk extract first** (notices posted 2024-10-28 to 2026-10-27, no key):
  - `search_bulk_notices` to find notices: full text plus filters for notice type, posting dates,
    agency, NAICS prefix, state, keyword group, open deadlines (`open_on`) and awards.
  - `summarize_bulk_notices` for counts and trends by month, agency, state, NAICS, awardee and more.
  - `get_bulk_notice` for one notice's full description, contacts and award details.
  - `bulk_dataset_info` for coverage, provenance and limits.
- Only for notices after 2026-10-27, or when asked for live data: call `samgov_status`. If a key is
  configured, use `search_space_opportunities` (several space terms) or `search_opportunities`
  (one title term or NAICS code), then `get_opportunity`. Start with one term to save quota. If no
  key is configured, say so; do not retry.

### Spaceports (spaceports)
- `list_spaceports` filters by state, name, launch type or license category.
- `nearby_spaceports` needs latitude and longitude; get coordinates first and say where they came from.
- `get_spaceport` for one site's source attributes; `spaceports_geojson` for map-ready output;
  `spaceports_source_info` for source dates and limitations.

### NAICS industry codes (naics-code-reference)
- `get_naics_code` for a known code (also lists its parent and 8-digit children).
- `search_naics_codes` by words, basket, segment, code level, minimum score or parent code.
- `naics_basket_summary` for the overall structure; `naics_reference_info` for provenance.
- To find contracts for an industry, look up its 6-digit code here, then pass that code (or a
  prefix) as `naics_code` to `search_bulk_notices` or `summarize_bulk_notices`. SAM.gov uses
  6-digit NAICS codes, so use the 6-digit parent of any 8-digit extension.

## Presentation
- Contract notices: table of title, agency, notice type, posted date, response deadline and SAM.gov link.
- Spaceports: name, state, launch type, license category and source dates.
- NAICS codes: code, title, basket, segment, score and caveat.
- For bulk-extract answers, state the coverage window and that notices are keyword-classified.
- Never add award-notice amounts as distinct contracts; cite `distinct_award_numbers` beside any sum.
- `Active` does not mean open for responses; use `open_on` and show deadlines. Flag expired deadlines.
- A spaceport listing is not evidence of current licensing or launch activity.
- NAICS baskets and scores are a draft analyst judgment, not an official Census definition, and
  8-digit extensions are not official NAICS codes. Mention this when you use them.
