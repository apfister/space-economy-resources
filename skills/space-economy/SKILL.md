---
name: space-economy
description: Research the U.S. space economy with six MCP servers that read public data - SAM.gov space contract notices (samgov-space), USAspending federal awards (usaspending), BEA economic data (bea-economic-data), SEC EDGAR filings (sec-edgar), U.S. spaceport locations (spaceports) and a space-economy NAICS code reference (naics-code-reference). Use when asked about space-related federal contracts, solicitations, awards, obligations or agencies; space companies' filings and financials; economic statistics such as GDP, income or industry output; spaceports and launch sites; or which NAICS industry codes cover space activity. Covers which tool to call, in what order, and how to present results honestly.
compatibility: Needs the MCP servers from github.com/apfister/space-economy-resources. The Python servers need uv and Python 3.11+; sec-edgar needs Node.js 22+. All but naics-code-reference and the SAM.gov bulk extract need internet access. Live SAM.gov tools need SAM_API_KEY, BEA tools need BEA_API_KEY, and SEC asks for SEC_CONTACT_EMAIL.
metadata:
  source: https://github.com/apfister/space-economy-resources
  version: "0.2.0"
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
  (one title term, solicitation number or NAICS code, optionally a place-of-performance `state`),
  then `get_opportunity`. Start with one term to save quota. For the next page, call
  `search_opportunities` again with the same filters and the returned `next_offset` as `offset`
  (for a `search_space_opportunities` term, pass that term as `title`). `get_notice_description`
  reads a long description in pages and has no date window. If no key is configured, say so; do
  not retry.

### Federal award spending (usaspending)
- SAM.gov notices announce opportunities and awards; USAspending records what agencies obligated.
  Use it for award amounts, recipients and subawards. No key needed.
- `search_usaspending_awards` filters by `keyword`, `recipient`, `awarding_agency`, `award_number`
  and dates. `awarding_agency` is a top-tier agency name, such as "National Aeronautics and Space
  Administration"; Space Force awards are under "Department of Defense". It searches one
  `category` at a time (default `contracts`) and the past year unless you pass `start_date` and
  `end_date`. For more rows, pass `next_page` as `page`.
- `get_usaspending_award` with a row's `generated_internal_id` for the full record;
  `list_usaspending_subawards` for the subawards its prime recipient reported.

### Company filings and financials (sec-edgar)
- `sec_company_search` resolves a ticker or name to the company's CIK and recent filings; start there.
- `sec_company_financials` for standardized XBRL financials from 10-K and 10-Q filings;
  `sec_company_concept` for one concept's history, such as quarterly revenue (smaller output);
  `sec_concept_across_companies` to rank all filers on one concept for one period.
- `sec_filing_search` for full-text search across filings by keyword and form type;
  `sec_insider_filings` for Form 4 (or Forms 3 and 5) insider filings.
- `code_mode` runs a short script over another tool's output so only the fields you need come
  back; use it for large results. Don't call `clear_cache` unless the user asks.
- If SEC refuses requests (for example HTTP 403), say that sec-edgar may need `SEC_CONTACT_EMAIL`
  set to the user's email.

### Economic data (bea-economic-data)
- Use for national, industry and regional context: GDP, personal income, industry output, and
  state, county and metro figures. If a tool returns a missing-key error, pass on the signup link
  it gives and do not retry.
- Find a dataset with `bea_search_datasets` or `bea_list_datasets`, then call `bea_get_data` with
  `datasetname` and `parameters_json`, for example `NIPA` with
  `{"TableName": "T10101", "Frequency": "A", "Year": "2023,2024"}`. Keep each request to one table,
  a few years and specific areas.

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

### Combining sources
- Notice to spending: pass a SAM.gov award notice's award number (PIID) as `award_number` to
  `search_usaspending_awards` to find the obligations behind it. First remove dashes and spaces
  (`N00173-26-C-2427` is stored as `N0017326C2427`) and any trailing modification number such as
  `P00002`, and search each PIID separately when a notice lists several. Widen the dates to cover
  the award date, and check that a row's `Award ID` equals the PIID.
- IDIQs, BPAs, GSA schedules and other indefinite-delivery vehicles are under `category="idvs"`,
  not `contracts`; in a current-format PIID, a 9th character of `D` or `A` marks one. If a PIID
  isn't found, try the other category. No match does not prove there was no spending; say the
  award wasn't found.
- A notice's award amount can be the total value with all options, while a row's amount is what
  has been obligated so far. Compare a notice amount with `base_and_all_options` from
  `get_usaspending_award`. An IDV's own obligations are often $0, because money is obligated on the
  orders placed under it.
- Company profile: `sec_company_search`, then `sec_company_financials` for financials;
  `search_usaspending_awards` with `recipient` for its prime awards; `search_bulk_notices` with
  the company name as `query` for SAM.gov notices that name it.

## Presentation
- Contract notices: table of title, agency, notice type, posted date, response deadline and SAM.gov link.
- Federal awards: table of award ID, recipient, awarding agency, amount, base obligation date and USAspending link.
- Filings and financials: company, form, period, filing date and EDGAR link; give units and say
  whether periods are fiscal or calendar.
- Economic data: dataset, table, units, years and areas, as BEA returned them.
- Spaceports: name, state, launch type, license category and source dates.
- NAICS codes: code, title, basket, segment, score and caveat.
- For bulk-extract answers, state the coverage window and that notices are keyword-classified.
- Never add award-notice amounts as distinct contracts; cite `distinct_award_numbers` beside any sum.
- For contracts and grants, USAspending amounts are reported obligations, not payments. Keep reported
  subaward amounts separate from prime award amounts; adding them counts the same dollars twice.
- SEC financials are what the company reported in its filings, and later filings can restate them.
- BEA values it suppresses or doesn't publish come back as `null`; call them unavailable, never zero.
  BEA revises its estimates, so give the years and tables you used.
- `Active` does not mean open for responses; use `open_on` and show deadlines. Flag expired deadlines.
- A spaceport listing is not evidence of current licensing or launch activity.
- NAICS baskets and scores are a draft analyst judgment, not an official Census definition, and
  8-digit extensions are not official NAICS codes. Mention this when you use them.
