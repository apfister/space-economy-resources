"""Read prime awards and reported subawards from USAspending.gov. No API key.

Local MCP server: stdio by default, or streamable HTTP via main_http."""

import os
from typing import Literal
from urllib.parse import quote

from fastmcp import FastMCP

from .federal_http import date_range, request_json

mcp = FastMCP("usaspending")
API = "https://api.usaspending.gov/api/v2"
AWARD_PAGE = "https://www.usaspending.gov/award/"
READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}
AwardCategory = Literal["contracts", "grants", "idvs", "loans", "direct_payments", "other"]
AWARD_TYPES = {
    "contracts": ["A", "B", "C", "D"],
    "grants": ["02", "03", "04", "05"],
    "idvs": ["IDV_A", "IDV_B", "IDV_B_A", "IDV_B_B", "IDV_B_C", "IDV_C", "IDV_D", "IDV_E"],
    "loans": ["07", "08"],
    "direct_payments": ["06", "10"],
    "other": ["09", "11", "-1"],
}
AWARD_FIELDS = [
    "Award ID", "generated_internal_id", "Recipient Name", "Recipient UEI", "Description",
    "Awarding Agency", "Awarding Sub Agency", "Funding Agency", "Primary Place of Performance",
    "Base Obligation Date",
]


def _award_path(award_id: str) -> str:
    award_id = award_id.strip()
    if not award_id or award_id in {".", ".."}:
        raise ValueError("Provide the generated_internal_id returned by USAspending search.")
    return quote(award_id, safe="")


def _page(data: dict) -> dict:
    metadata = data["page_metadata"]
    page = metadata["page"]
    return {"results": data["results"], "page": page,
            "next_page": page + 1 if metadata["hasNext"] else None}


def _validate_page(page: int, limit: int) -> None:
    if page < 1 or not 1 <= limit <= 100:
        raise ValueError("Use page 1 or greater and a limit from 1 to 100.")


@mcp.tool(annotations=READ_ONLY)
def search_usaspending_awards(
    keyword: str | None = None,
    category: AwardCategory = "contracts",
    awarding_agency: str | None = None,
    recipient: str | None = None,
    award_number: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    page: int = 1,
    limit: int = 10,
) -> dict:
    """Search federal prime awards by keyword, award category, awarding agency, recipient, or award number.

    Use a top-tier awarding agency name and optionally a PIID, FAIN, or URI as award_number.
    Dates use YYYY-MM-DD and default to the past year. Search one category at a time.
    Use next_page for more results and generated_internal_id to open an award or list its subawards.
    """
    _validate_page(page, limit)
    start, end = date_range(start_date, end_date, 365)
    filters = {"award_type_codes": AWARD_TYPES[category],
               "time_period": [{"start_date": start.isoformat(), "end_date": end.isoformat()}]}
    if keyword:
        filters["keywords"] = [keyword]
    if awarding_agency:
        filters["agencies"] = [{"type": "awarding", "tier": "toptier", "name": awarding_agency}]
    if recipient:
        filters["recipient_search_text"] = [recipient]
    if award_number:
        filters["award_ids"] = [award_number]

    amount = "Loan Value" if category == "loans" else "Award Amount"
    fields = [*AWARD_FIELDS, amount]
    if category in {"contracts", "idvs"}:
        fields.extend(["NAICS", "PSC"])
    data = request_json("USAspending.gov", f"{API}/search/spending_by_award/", payload={
        "filters": filters, "fields": fields, "page": page, "limit": limit,
        "spending_level": "awards", "sort": amount, "order": "desc",
    })
    result = _page(data)
    result["results"] = [
        {**row, "source_url": AWARD_PAGE + _award_path(award_id) if (award_id := row.get("generated_internal_id")) else None}
        for row in result["results"]
    ]
    return {**result, "category": category, "messages": data.get("messages", [])}


@mcp.tool(annotations=READ_ONLY)
def get_usaspending_award(award_id: str) -> dict:
    """Read one USAspending prime award using generated_internal_id or the numeric internal ID."""
    path = _award_path(award_id)
    award = request_json("USAspending.gov", f"{API}/awards/{path}/")
    public_id = _award_path(award.get("generated_unique_award_id") or award_id)
    return {"source_url": AWARD_PAGE + public_id, "award": award}


@mcp.tool(annotations=READ_ONLY)
def list_usaspending_subawards(award_id: str, page: int = 1, limit: int = 10) -> dict:
    """List reported subawards for a prime award. Use its generated_internal_id and next_page.

    Reported subaward amounts are distinct from the prime award's obligations.
    """
    _validate_page(page, limit)
    path = _award_path(award_id)
    data = request_json("USAspending.gov", f"{API}/subawards/", payload={
        "award_id": award_id.strip(), "page": page, "limit": limit, "sort": "action_date", "order": "desc",
    })
    return {**_page(data), "prime_award_id": award_id.strip(), "source_url": AWARD_PAGE + path}


def main():
    mcp.run(transport="stdio", show_banner=False)


def main_http():
    """Serve over streamable HTTP for MCP hosts that connect by URL."""
    mcp.run(transport="http", show_banner=False,
            host=os.environ.get("USASPENDING_MCP_HOST", "127.0.0.1"),
            port=int(os.environ.get("USASPENDING_MCP_PORT", "8768")))


if __name__ == "__main__":
    main()
